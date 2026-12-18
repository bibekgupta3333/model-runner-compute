"""Offline integration checks for the authenticated single-user chat proxy."""

import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from optimizer import AUTO, CLOUD, LOCAL, MLX, Proxy


CHAT = "/v1/chat/completions"
REQUEST = {"model": CLOUD, "messages": [{"role": "user", "content": "private input"}],
           "temperature": 0}
ANSWER = b'{"choices":[{"message":{"content":"OK"},"finish_reason":"stop"}]}'
STREAM = (b': ping\n\ndata: {"choices":[{"delta":{"content":"OK"}}]}\n\n'
          b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
          b'data: {"choices":[],"usage":{"completion_tokens":1}}\n\ndata: [DONE]\n\n')


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers, body))
        status, payload = self.server.reply
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload) + getattr(self.server, "missing", 0)))
        self.send_header("X-Private", "omit")
        self.end_headers()
        if hasattr(self.server, "release"):
            split = payload.index(b"data: [DONE]")
            self.wfile.write(payload[:split])
            self.server.release.wait(3)
            self.wfile.write(payload[split:])
        else:
            self.wfile.write(payload)


class ProxyTests(unittest.TestCase):
    def serve(self, server: ThreadingHTTPServer) -> str:
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.cloud = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        self.local = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        for server in (self.cloud, self.local):
            server.calls = []
            server.reply = (200, ANSWER)
        self.origin = self.serve(self.cloud)
        self.local_origin = self.serve(self.local)
        self.start_proxy()

    def start_proxy(self, key: str = "client", ttl: int = 600) -> None:
        self.key = key
        self.proxy = Proxy(0, self.origin, "backend", key, self.directory, self.local_origin, ttl)
        self.serve(self.proxy)

    def request(self, body: dict | bytes | None = REQUEST, path: str = CHAT,
                **headers: str) -> tuple[int, dict, bytes]:
        conn = HTTPConnection("127.0.0.1", self.proxy.server_port, timeout=5)
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        headers.setdefault("Authorization", "Bearer " + self.key)
        try:
            conn.request("GET" if body is None else "POST", path, body, headers)
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def test_auth_and_route_allowlist(self) -> None:
        self.assertEqual(self.proxy.server_address[0], "127.0.0.1")
        for path, body in (("/v1/models", None), (CHAT, REQUEST)):
            self.assertEqual(self.request(body, path, Authorization="Bearer backend")[0], 401)
        self.assertEqual(self.request(None, "/debug")[0], 404)
        self.assertEqual(self.request(REQUEST, "/api/pull")[0], 404)
        self.assertEqual(self.request(dict(REQUEST, model="absent"))[0], 404)
        models = json.loads(self.request(None, "/v1/models")[2])
        self.assertEqual({m["id"] for m in models["data"]}, {CLOUD, LOCAL, AUTO})
        self.assertFalse(self.cloud.calls or self.local.calls)

    def test_bad_inputs_never_forwarded(self) -> None:
        for body in (b"{", b"null", dict(REQUEST, messages=[]), dict(REQUEST, messages=[1]),
                     dict(REQUEST, stream="no"), dict(REQUEST, tools=[None]),
                     dict(REQUEST, model=AUTO, messages=[{"role": "user", "content": "\ud800"}])):
            with self.subTest(body=body):
                self.assertEqual(self.request(body)[0], 400)
        self.assertEqual(self.request(b"")[0], 413)
        self.assertEqual(self.request(b"{}", **{"Transfer-Encoding": "identity"})[0], 413)
        self.assertFalse(self.cloud.calls or self.local.calls)

    def test_credentials_and_request_privacy(self) -> None:
        status, headers, data = self.request(Cookie="private", **{"X-Runner-Tools": "all"})
        self.assertEqual((status, data), (200, ANSWER))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("X-Private", headers)
        path, forwarded, body = self.cloud.calls[0]
        self.assertEqual((path, body), (CHAT, REQUEST))
        self.assertEqual(forwarded["Authorization"], "Bearer backend")
        self.assertNotIn("Cookie", forwarded)
        self.assertNotIn("X-Runner-Tools", forwarded)
        for file in self.directory.iterdir():
            for secret in (b"private input", b"backend", b"client"):
                self.assertNotIn(secret, file.read_bytes())

    def test_cache_survives_restart_but_not_credential_change_or_expiry(self) -> None:
        self.assertEqual(self.request()[1]["X-Runner-Cache"], "miss")
        self.start_proxy()
        self.assertEqual(self.request()[1]["X-Runner-Cache"], "hit")
        self.start_proxy("new-key")
        self.assertEqual(self.request()[1]["X-Runner-Cache"], "miss")
        with patch("optimizer.time.time", return_value=10**10):
            self.assertEqual(self.request()[1]["X-Runner-Cache"], "miss")
        self.start_proxy(ttl=0)
        self.assertEqual(self.request()[1]["X-Runner-Cache"], "bypass")

    def test_stream_usage_and_done_are_replayed_verbatim(self) -> None:
        self.request()
        self.cloud.reply = (200, STREAM)
        for expected in ("miss", "hit"):
            status, headers, data = self.request(dict(REQUEST, stream=True))
            self.assertEqual((status, data), (200, STREAM))
            self.assertEqual(headers["Content-Type"], "text/event-stream")
            self.assertEqual(headers["X-Runner-Cache"], expected)
        self.assertEqual(len(self.cloud.calls), 2)

    def test_first_chunk_reaches_client_before_upstream_finishes(self) -> None:
        self.cloud.reply = (200, STREAM)
        self.cloud.release = threading.Event()
        conn = HTTPConnection("127.0.0.1", self.proxy.server_port, timeout=2)
        try:
            conn.request("POST", CHAT, json.dumps(dict(REQUEST, stream=True)),
                         {"Authorization": "Bearer client"})
            response = conn.getresponse()
            first = response.readline()
            self.assertEqual(first, b": ping\n")
            self.cloud.release.set()
            self.assertEqual(first + response.read(), STREAM)
        finally:
            self.cloud.release.set()
            conn.close()

    def test_http_body_shorter_than_declared_never_cached(self) -> None:
        self.cloud.missing = 8
        for _ in range(2):
            self.assertNotEqual(self.request()[1]["X-Runner-Cache"], "hit")
        self.assertEqual(len(self.cloud.calls), 2)

    def test_incomplete_errors_and_generated_tool_calls_never_cached(self) -> None:
        cases = [
            (429, b'{"error":{"message":"busy"}}', False),
            (200, STREAM.split(b"data: [DONE]")[0], True),
            (200, b'data: {"error":"broken"}\n\ndata: [DONE]\n\n', True),
            (200, ANSWER.replace(b'"stop"', b'"length"'), False),
            (200, ANSWER.replace(b'"content"', b'"tool_calls":[{}],"content"'), False),
            (200, b"not-json", False),
        ]
        for status, data, stream in cases:
            self.cloud.reply = (status, data)
            for _ in range(2):
                actual, headers, response = self.request(dict(REQUEST, stream=stream))
                self.assertEqual((actual, response), (status, data))
                self.assertNotEqual(headers["X-Runner-Cache"], "hit")

    def test_cache_bypass(self) -> None:
        self.request()
        for directive in ("no-cache", "no-store", "No-Store"):
            self.assertEqual(self.request(**{"Cache-Control": directive})[1]["X-Runner-Cache"], "bypass")
        for options in ({"temperature": 0.4}, {"n": 2}, {"response_format": {"type": "json_object"}}):
            self.assertEqual(self.request({**REQUEST, **options})[1]["X-Runner-Cache"], "bypass")

    def test_tool_filter_and_opt_out(self) -> None:
        tools = [{"type": "function", "function": {"name": name}}
                 for name in ["read", *(f"mcp_calendar_{i}" for i in range(20))]]
        body = dict(REQUEST, tools=tools, model=AUTO)
        for extra, expected in (({}, tools[:1]), ({"X-Runner-Tools": "all"}, tools)):
            status, headers, _ = self.request(body, **extra)
            self.assertEqual((status, headers["X-Runner-Cache"]), (200, "bypass"))
            self.assertEqual(self.cloud.calls[-1][2], dict(body, model=CLOUD, tools=expected))

    def test_auto_routes_short_text_without_leaking_credentials(self) -> None:
        for model in (AUTO, LOCAL):
            status, headers, _ = self.request(dict(REQUEST, model=model))
            self.assertEqual((status, headers["X-Runner-Route"]), (200, "mlx"))
        _, forwarded, body = self.local.calls[0]
        self.assertNotIn("Authorization", forwarded)
        self.assertEqual(body["model"], MLX)
        self.assertFalse(self.cloud.calls)
        for options in ({"max_tokens": 257}, {"messages": REQUEST["messages"] * 2},
                        {"messages": [{"role": "user", "content": "é" * 513}]}):
            result = self.request({**REQUEST, **options, "model": AUTO})
            self.assertEqual(result[1]["X-Runner-Route"], "aws")

    def test_connection_failure_falls_back_only_for_auto(self) -> None:
        self.local.shutdown()
        self.local.server_close()
        status, headers, _ = self.request(dict(REQUEST, model=AUTO))
        self.assertEqual((status, headers["X-Runner-Route"]), (200, "aws"))
        self.assertEqual(self.request(dict(REQUEST, model=LOCAL))[0], 502)
        self.assertEqual(len(self.cloud.calls), 1)

    def test_local_errors_do_not_replay_to_cloud(self) -> None:
        self.local.reply = (503, b'{"error":"busy"}')
        self.assertEqual(self.request(dict(REQUEST, model=AUTO))[0], 503)
        self.assertFalse(self.cloud.calls)

    def test_reject_insecure_upstreams(self) -> None:
        for cloud, local in (("http://example.org", None), ("https://key@example.org", None),
                             (self.origin, "https://example.org"), (self.origin, "http://127.0.0.1:8081/test")):
            with self.assertRaises(ValueError):
                with Proxy(0, cloud, "backend", "client", self.directory, local):
                    pass

    def test_prewarm_only_uses_opted_in_static_prefix(self) -> None:
        path = "/optimizer/prewarm"
        prompt = {"role": "system", "content": "Stable instructions. " * 40}
        body = dict(REQUEST, messages=[prompt] + REQUEST["messages"])
        remember = {"X-Runner-Remember": "system"}
        self.request(body)
        self.request(body, **remember, **{"Cache-Control": "no-store"})
        self.assertEqual(self.request({}, path)[0], 404)
        self.request(body, **remember)
        self.request(body, **remember)
        alternate = {"role": "system", "content": "Other instructions. " * 40}
        self.request(dict(body, messages=[alternate] + REQUEST["messages"]), **remember)
        self.start_proxy()
        self.assertEqual(self.request({}, path, Authorization="Bearer wrong")[0], 401)
        self.assertEqual(self.request({}, path)[1]["X-Runner-Cache"], "bypass")
        sent = self.cloud.calls[-1][2]
        self.assertEqual(sent["messages"][0], prompt)
        self.assertEqual(sent["max_tokens"], 1)
        self.assertNotIn("private input", json.dumps(sent))
        with patch("optimizer.time.time", return_value=10**10):
            self.assertEqual(self.request({}, path)[0], 404)
