"""Single-user OpenAI chat proxy. Only the gateway credential leaves this machine."""
import argparse
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import closing
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import takewhile
from pathlib import Path
from urllib.parse import urlsplit

from context_policy import reduce_request

CLOUD = "qwen3-coder-30b"
AUTO = "runner-auto"
LOCAL = "runner-local"
MLX = "mlx-community/Qwen2.5-Coder-0.5B-Instruct-4bit"
LIMIT = 2 * 1024 * 1024
ROOT = Path(__file__).resolve().parent
STATE = ROOT / ".deployment" / "optimizer"


def local_candidate(body: dict) -> bool:
    messages = body["messages"]
    return (len(messages) == 1 and messages[0].get("role") == "user"
            and isinstance(messages[0].get("content"), str)
            and len(messages[0]["content"].encode()) <= 1024
            and body.keys() <= {"model", "messages", "temperature", "max_tokens", "stream",
                                "stream_options"}
            and type(body.get("max_tokens", 256)) is int
            and 0 < body.get("max_tokens", 256) <= 256)


def cacheable(body: dict) -> bool:
    return (body.get("temperature") == 0 and body.get("n", 1) == 1
            and not any(k in body for k in ("tools", "functions", "tool_choice", "response_format"))
            and all(m.get("role") in ("system", "user", "assistant")
                    and isinstance(m.get("content"), str)
                    and not m.get("tool_calls") and not m.get("function_call")
                    for m in body["messages"]))


def complete(data: bytes, stream: bool) -> bool:
    """Never cache a partial stream, a tool invocation or an error."""
    try:
        if stream:
            chunks = [line[5:].strip() for line in data.splitlines() if line.startswith(b"data:")]
            if not chunks or chunks.pop() != b"[DONE]":
                return False
            events = (json.loads(chunk) for chunk in chunks)
        else:
            events = iter([json.loads(data)])
        text = stopped = False
        for event in events:
            if event.get("error"):
                return False
            for choice in event.get("choices", []):
                msg = choice.get("delta" if stream else "message", {})
                if msg.get("tool_calls") or msg.get("function_call"):
                    return False
                text |= bool(msg.get("content"))
                stopped |= choice.get("finish_reason") == "stop"
        return text and stopped
    except (ValueError, TypeError, AttributeError):
        return False


class ResponseCache:
    def __init__(self, directory: Path, ttl: int):
        self.path = directory / "responses.sqlite"
        self.ttl = ttl
        self.lock = threading.Lock()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS replies (key TEXT PRIMARY KEY, expires REAL, data BLOB)")
            db.execute("DELETE FROM replies WHERE expires <= ?", (time.time(),))

    def get(self, key: str) -> bytes | None:
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT data FROM replies WHERE key=? AND expires>?",
                             (key, time.time())).fetchone()
            return row[0] if row else None

    def put(self, key: str, data: bytes) -> None:
        now = time.time()
        with self.lock, closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO replies VALUES (?,?,?)", (key, now + self.ttl, data))
            db.execute("DELETE FROM replies WHERE expires<=? OR key IN "
                       "(SELECT key FROM replies ORDER BY expires DESC LIMIT -1 OFFSET 128)", (now,))


class Prefixes:
    """Opt-in static templates for rebuilding an evicted server prefix."""
    def __init__(self, directory: Path, cloud: str, key: str):
        self.path = directory / "prefixes.sqlite"
        self.scope = hmac.new(key.encode(), cloud.encode(), hashlib.sha256).hexdigest()
        self.lock = threading.Lock()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS templates "
                       "(scope TEXT, digest TEXT PRIMARY KEY, body TEXT, hits INTEGER, seen REAL)")
            db.execute("DELETE FROM templates WHERE scope != ? OR seen < ?",
                       (self.scope, time.time() - 86400))

    def remember(self, body: dict) -> None:
        messages = list(takewhile(lambda m: m.get("role") in ("system", "developer"),
                                  body["messages"]))
        if not messages or any(not isinstance(m.get("content"), str) for m in messages):
            return
        prefix = {"messages": [{"role": m["role"], "content": m["content"]} for m in messages]}
        if body.get("tools"):
            prefix["tools"] = body["tools"]
        text = json.dumps(prefix, ensure_ascii=False)
        if not 512 <= len(text.encode()) <= 32768:
            return
        digest = hashlib.sha256(text.encode()).hexdigest()
        with self.lock, closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM templates WHERE seen < ?", (time.time() - 86400,))
            db.execute("INSERT INTO templates VALUES (?,?,?,1,?) ON CONFLICT(digest) "
                       "DO UPDATE SET hits=hits+1, seen=excluded.seen",
                       (self.scope, digest, text, time.time()))
            db.execute("DELETE FROM templates WHERE digest IN (SELECT digest FROM templates "
                       "ORDER BY seen DESC LIMIT -1 OFFSET 8)")

    def predict(self) -> dict | None:
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT body FROM templates WHERE scope=? AND seen>=? "
                             "ORDER BY hits DESC, seen DESC LIMIT 1",
                             (self.scope, time.time() - 86400)).fetchone()
        if not row:
            return None
        body = json.loads(row[0])
        body["messages"].append({"role": "user", "content": "Reply OK without using tools."})
        return dict(body, model=CLOUD, temperature=0, max_tokens=1, stream=False)


def connection(base: str) -> HTTPConnection:
    url = urlsplit(base)
    if url.path not in ("", "/") or url.username or url.password or url.query or url.fragment:
        raise ValueError("Provide the upstream origin without paths or credentials")
    if url.scheme == "https" and url.hostname:
        return HTTPSConnection(url.hostname, url.port, timeout=650)
    if url.scheme == "http" and url.hostname == "127.0.0.1":
        return HTTPConnection(url.hostname, url.port, timeout=650)
    raise ValueError("Only HTTPS and loopback HTTP upstreams are supported")


class Proxy(ThreadingHTTPServer):
    def __init__(self, port: int, cloud: str, backend_key: str, key: str, directory: Path,
                 local: str | None = None, ttl: int = 600):
        if not key or not backend_key:
            raise ValueError("Missing credential")
        connection(cloud)
        if local and not local.startswith("http://127.0.0.1:"):
            raise ValueError("MLX must run on loopback")
        if local:
            connection(local)
        self.cloud, self.local = cloud, local
        self.backend_key, self.key = backend_key, key
        self.cache = ResponseCache(directory, ttl) if ttl > 0 else None
        self.prefixes = Prefixes(directory, cloud, key)
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    server: Proxy
    timeout = 30

    def log_message(self, *args: object) -> None:
        pass  # No request bodies, URLs or authorization values in logs.

    def reply(self, status: int, obj: dict) -> None:
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self) -> bool:
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                   ("Bearer " + self.server.key).encode()):
            self.reply(401, {"error": {"message": "Unauthorized"}})
            return False
        return True

    def do_GET(self) -> None:
        if not self.authorized():
            return
        if self.path != "/v1/models":
            self.reply(404, {"error": {"message": "Unknown endpoint"}})
            return
        names = [CLOUD, AUTO] + ([LOCAL] if self.server.local else [])
        self.reply(200, {"object": "list", "data": [
            {"id": name, "object": "model", "owned_by": "runner"} for name in names]})

    def do_POST(self) -> None:
        if not self.authorized():
            return
        if self.path == "/optimizer/prewarm":
            size = self.headers.get("Content-Length", "0")
            if (self.headers.get("Transfer-Encoding") or size not in ("0", "2")
                    or self.rfile.read(int(size)) not in (b"", b"{}")):
                self.reply(400, {"error": {"message": "Use an empty prewarm request"}})
                return
            body = self.server.prefixes.predict()
            if not body:
                self.reply(404, {"error": {"message": "No saved prefix"}})
                return
            self.started = False
            try:
                self.forward(body, False)
            except (OSError, HTTPException):
                if not self.started:
                    self.reply(502, {"error": {"message": "Runner unavailable"}})
            return
        if self.path != "/v1/chat/completions":
            self.reply(404, {"error": {"message": "Unknown endpoint"}})
            return
        try:
            self.connection.settimeout(30)
            length = int(self.headers.get("Content-Length", "0"))
            if self.headers.get("Transfer-Encoding") or not 0 < length <= LIMIT:
                self.reply(413, {"error": {"message": "Supply a body of at most 2 MiB"}})
                return
            body = json.loads(self.rfile.read(length))
            if (not isinstance(body, dict) or not isinstance(body.get("messages"), list)
                    or not body["messages"] or not all(isinstance(m, dict) for m in body["messages"])
                    or not isinstance(body.get("stream", False), bool)
                    or not isinstance(body.get("tools", []), list)
                    or not all(isinstance(t, dict) for t in body.get("tools", []))):
                raise ValueError
            model = body.get("model")
            if model not in (AUTO, CLOUD) and not (model == LOCAL and self.server.local):
                self.reply(404, {"error": {"message": "Unknown model"}})
                return
            if self.headers.get("X-Runner-Tools") != "all" and body.get("tools"):
                body = reduce_request(body)
            if len(json.dumps(body, ensure_ascii=False, allow_nan=False).encode()) > LIMIT:
                raise ValueError
            local = model == LOCAL or (model == AUTO and self.server.local and local_candidate(body))
        except (ValueError, TypeError, AttributeError, KeyError, RecursionError, TimeoutError):
            self.reply(400, {"error": {"message": "Invalid chat request"}})
            return
        self.started = False
        try:
            if local:
                try:
                    self.forward(body, True)
                    return
                except (ConnectionRefusedError, ConnectionResetError):
                    if model != AUTO or self.started:
                        raise
            self.forward(body, False)
        except (HTTPException, OSError, sqlite3.Error):
            if not self.started:
                self.reply(502, {"error": {"message": "Runner unavailable"}})

    def forward(self, body: dict, local: bool) -> None:
        base = self.server.local if local else self.server.cloud
        outgoing = dict(body, model=MLX if local else CLOUD)
        if local:
            outgoing.setdefault("max_tokens", 256)
        stream = outgoing.get("stream", False)
        data = json.dumps(outgoing, ensure_ascii=False, separators=(",", ":")).encode()
        cache = self.server.cache
        controls = self.headers.get("Cache-Control", "").lower()
        if self.path == "/optimizer/prewarm" or "no-cache" in controls or "no-store" in controls or not cacheable(outgoing):
            cache = None
        key = hmac.new(self.server.key.encode(), base.encode() + b"\0" + data, hashlib.sha256).hexdigest()
        hit = cache.get(key) if cache else None
        headers = {"Content-Type": "application/json"}
        if not local:
            headers["Authorization"] = "Bearer " + self.server.backend_key
        conn = connection(base)
        try:
            status = 200
            if hit is None:
                conn.request("POST", "/v1/chat/completions", data, headers)
                response = conn.getresponse()
                status = response.status
            if (not local and status == 200 and self.path == "/v1/chat/completions"
                    and self.headers.get("X-Runner-Remember") == "system" and "no-store" not in controls):
                self.server.prefixes.remember(outgoing)
            self.started = True
            self.send_response(status)
            self.send_header("Content-Type", "text/event-stream" if stream and status == 200 else "application/json")
            self.send_header("X-Runner-Cache", "hit" if hit else "miss" if cache else "bypass")
            self.send_header("X-Runner-Route", "mlx" if local else "aws")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if hit is not None:
                self.wfile.write(hit)
                return
            saved = bytearray()
            while chunk := response.read1(65536):
                self.wfile.write(chunk)
                if cache and status == 200:
                    if len(saved) + len(chunk) > 512 * 1024:
                        cache = None
                    else:
                        saved.extend(chunk)
            if cache and status == 200 and not response.length and complete(bytes(saved), stream):
                cache.put(key, bytes(saved))
        finally:
            conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud", required=True, help="HTTPS gateway origin including port")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--mlx", action="store_true")
    parser.add_argument("--ttl", type=int, default=600, help="Response cache seconds, 0 disables")
    args = parser.parse_args()
    os.umask(0o077)
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    secret = STATE / "client.token"
    if not secret.exists():
        with secret.open("x") as f:
            f.write(secrets.token_hex(32))
    with Proxy(args.port, args.cloud, (ROOT / "nginx/private/client.token").read_text().strip(),
               secret.read_text().strip(), STATE, "http://127.0.0.1:8081" if args.mlx else None,
               args.ttl) as server:
        print(f"Listening on http://127.0.0.1:{server.server_port}/v1", file=sys.stderr, flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
