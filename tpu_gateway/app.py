"""Cloud Run entrypoint for the GCP-only TPU gateway."""
import asyncio
from contextlib import asynccontextmanager
import hmac
import json
import logging
import os
import time
import uuid

import anyio
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from google.auth.transport.requests import Request as GoogleRequest
from google.cloud import tasks_v2
from google.oauth2 import id_token
import httpx

from .state import HOURS, FirestoreStore, Lifecycle


def dispatch(env: dict) -> None:
    url = env["SERVICE_URL"].rstrip("/")
    client = tasks_v2.CloudTasksClient()
    queue = client.queue_path(env["PROJECT_ID"], env["REGION"], env["QUEUE"])
    client.create_task(parent=queue, task={"http_request": {
        "http_method": tasks_v2.HttpMethod.POST,
        "url": url + "/internal/tick",
        "oidc_token": {"audience": url, "service_account_email": env["CALLER_EMAIL"]},
    }}, timeout=5, retry=None)


def bearer(request: Request) -> str:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not value or not value.isascii():
        raise HTTPException(401, "Missing or invalid credentials")
    return value


def payload(body: bytes, model: str) -> dict:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid JSON") from None
    if not isinstance(data, dict) or data.get("model") != model:
        raise HTTPException(400, "Select the model returned by /v1/models")
    if not isinstance(data.get("stream", False), bool):
        raise HTTPException(400, "Expected a boolean stream option")
    messages = data.get("messages")
    if not isinstance(messages, list) or not messages:
        raise HTTPException(400, "Expected messages")
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in (
                "system", "developer", "user", "assistant", "tool"):
            raise HTTPException(400, "Invalid message")
        content = message.get("content")
        if isinstance(content, list):
            if not all(isinstance(p, dict) and p.get("type") == "text"
                       and isinstance(p.get("text"), str) for p in content):
                raise HTTPException(400, "Only text input supported")
        elif not isinstance(content, str) and not (content is None and message.get("tool_calls")):
            raise HTTPException(400, "Expected message content")
    if any(key in data for key in ("chat_template", "chat_template_kwargs", "mm_processor_kwargs")):
        raise HTTPException(400, "Runtime overrides disabled")
    return data


class Relay(StreamingResponse):
    """Keep the lease through the final byte, even for a disconnected client."""
    def __init__(self, upstream: httpx.Response, life: Lifecycle, lease: str, deadline: float):
        self.upstream, self.life, self.lease = upstream, life, lease
        self.deadline = deadline
        super().__init__(upstream.aiter_bytes(), status_code=upstream.status_code,
                         media_type=upstream.headers.get("content-type", "application/json"),
                         headers={"Cache-Control": "no-store"})

    async def __call__(self, scope, receive, send) -> None:
        unhealthy = False
        try:
            with anyio.fail_after(max(0, self.deadline - time.monotonic())):
                await super().__call__(scope, receive, send)
        except (httpx.HTTPError, TimeoutError):
            unhealthy = True
            raise
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await self.upstream.aclose()
                finally:
                    await asyncio.to_thread(self.life.release, self.lease, unhealthy)


def create_app(env=None, life=None, enqueue=dispatch, transport=None) -> FastAPI:
    env = os.environ if env is None else env

    @asynccontextmanager
    async def lifespan(app):
        if not env["API_TOKEN"]:
            raise RuntimeError("API_TOKEN is required")
        if life is None:
            from .cloud import Adapter
            store = FirestoreStore(env["PROJECT_ID"], env["DATABASE"], env["STACK_NAME"])
            app.state.life = Lifecycle(store, Adapter(), int(env["IDLE_MINUTES"]) * 60)
        else:
            app.state.life = life
        async with httpx.AsyncClient(transport=transport, trust_env=False,
                                     timeout=httpx.Timeout(600, connect=5)) as client:
            app.state.client = client
            yield

    api = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    async def authenticated(request: Request) -> Lifecycle:
        if not hmac.compare_digest(bearer(request), env["API_TOKEN"]):
            raise HTTPException(401, "Missing or invalid credentials")
        return api.state.life

    @api.post("/internal/tick")
    def tick(request: Request):
        token = bearer(request)
        try:
            claims = id_token.verify_oauth2_token(
                token, GoogleRequest(), audience=env["SERVICE_URL"].rstrip("/"))
        except (ValueError, TypeError):
            raise HTTPException(403, "Invalid service identity") from None
        if claims.get("email") != env["CALLER_EMAIL"] or claims.get("email_verified") is not True:
            raise HTTPException(403, "Invalid service identity")
        return {"action": api.state.life.tick()}

    @api.get("/v1/models")
    async def models(gateway: Lifecycle = Depends(authenticated)):
        return {"object": "list", "data": [{"id": gateway.adapter.model, "object": "model",
                                            "created": 0, "owned_by": "runner"}]}

    @api.get("/status")
    def status(gateway: Lifecycle = Depends(authenticated)):
        return gateway.status()

    def wake() -> None:
        try:
            enqueue(env)
        except Exception as exc:
            logging.warning("Dispatch failed (%s), scheduler will reconcile", type(exc).__name__)

    def control(operation: str, gateway: Lifecycle):
        phase, _, notify = gateway.request(operation)
        if phase == "closed":
            raise HTTPException(403, f"TPU available daily {HOURS}")
        if notify:
            wake()
        return JSONResponse(gateway.status(), status_code=200 if phase in ("ready", "stopped") else 202)

    @api.post("/warm")
    def warm(gateway: Lifecycle = Depends(authenticated)):
        return control("warm", gateway)

    @api.post("/stop")
    def stop(gateway: Lifecycle = Depends(authenticated)):
        return control("stop", gateway)

    @api.post("/v1/chat/completions")
    async def chat(request: Request, gateway: Lifecycle = Depends(authenticated)):
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 2 * 1024 * 1024:
                raise HTTPException(413, "Request too large")
            body.extend(chunk)
        data = payload(body, gateway.adapter.model)
        lease = uuid.uuid4().hex
        deadline = time.monotonic() + min(90, int(env.get("COLD_WAIT_SECONDS", "10")))
        while True:
            phase, ip, notify = await asyncio.to_thread(gateway.request, "chat", lease)
            if notify:
                await asyncio.to_thread(wake)
            if phase == "closed":
                return JSONResponse({"error": {"type": "outside_hours",
                                                "message": f"TPU available daily {HOURS}"}}, 403)
            if phase == "ready":
                break
            if phase != "starting" or time.monotonic() >= deadline:
                return JSONResponse({"error": {"message": f"Worker {phase}. Check /status.",
                                                "type": "unavailable"}}, 503,
                                    headers={"Retry-After": "15"})
            await asyncio.sleep(2)

        try:
            client = api.state.client
            deadline = time.monotonic() + 680
            outgoing = client.build_request(
                "POST", f"http://{ip}:8081/v1/chat/completions", json=data,
                headers={"Authorization": "Bearer " + gateway.adapter.token})
            with anyio.fail_after(650):
                upstream = await client.send(outgoing, stream=True)
            return Relay(upstream, gateway, lease, deadline)
        except BaseException as exc:
            unavailable = isinstance(exc, (TimeoutError, httpx.HTTPError))
            with anyio.CancelScope(shield=True):
                await asyncio.to_thread(gateway.release, lease, unavailable)
            if unavailable:
                raise HTTPException(503, "Worker unavailable", headers={"Retry-After": "15"}) from None
            raise

    return api


app = create_app()
