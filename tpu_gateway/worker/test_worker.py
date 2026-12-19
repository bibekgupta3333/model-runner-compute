"""Offline worker tests with synthetic files and loopback HTTP only."""
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile
import threading
from typing import Iterator
import unittest
from unittest.mock import patch

from tpu_gateway.worker import profiles, startup_script, validate_profile
from tpu_gateway.worker import profile, runtime


class WorkerTests(unittest.TestCase):
    def test_warmup_exercises_short_prompt_sizes(self) -> None:
        responses = [BytesIO()] + [BytesIO(b'{"choices":[{}]}') for _ in range(5)]
        with patch.object(runtime, "urlopen", side_effect=responses) as send:
            runtime.warmup("alternate")
        calls = [json.loads(c.args[0].data) for c in send.call_args_list[1:]]
        self.assertEqual([r["messages"][0]["content"].count("test ") for r in calls],
                         [0, 10, 45, 90, 140])
        self.assertTrue(all(r["model"] == "alternate" and r["max_tokens"] == 2 for r in calls))

    def test_profiles_and_bounds(self) -> None:
        for model in profiles():
            script = startup_script(model, "test-bucket", "a" * 48, 30, cache_key="b" * 48)
            subprocess.run(["bash", "-n"], input=script, text=True, check=True)
            self.assertIn("--on-active=30m", script)
            self.assertNotIn("a" * 48, script)
            self.assertLess(len(script.encode()), 256 * 1024)
        for model in ["no-such-model", "$(whoami)"]:
            with self.assertRaises(ValueError):
                startup_script(model, "valid-name", "x" * 48)
        cfg = profiles()["qwen3-coder-30b"]
        cfg["files"]["../bad.json"] = [5, "0" * 40]
        with self.assertRaises(ValueError):
            validate_profile("alias", cfg)

    def test_profile_helper(self) -> None:
        data = {"sha": "a" * 40, "siblings": [
            {"rfilename": "config.json", "size": 17, "blobId": "b" * 40},
            {"rfilename": "model.safetensors", "size": 500, "blobId": "z" * 40,
             "lfs": {"sha256": "c" * 64}},
            {"rfilename": "nested/bad.json"}, {"rfilename": "unsafe.py"}]}
        with patch.object(profile.urllib.request, "urlopen",
                          return_value=BytesIO(json.dumps(data).encode())):
            cfg = profile.profile("Test/Model", "main")
        validate_profile("test", cfg)
        self.assertEqual(cfg["files"], {"config.json": [17, "b" * 40],
                                        "model.safetensors": [500, "c" * 64]})

    def test_cache_integrity(self) -> None:
        cfg = {"cache_key": "secret", "revision": "fixed", "repo": "test/fake",
               "files": {"model.safetensors": [4, sha256(b"test").hexdigest()]}}
        with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "WEIGHTS", Path(tmp)):
            with patch.object(runtime, "storage", return_value=BytesIO(b"bad!")), \
                    patch.object(runtime.subprocess, "run") as curl:
                with self.assertRaises(ValueError):
                    runtime.stage(cfg, "model.safetensors")
                curl.assert_called_once()
                args = curl.call_args.args[0]
                # Redirect responses can exceed the size of a small config file.
                self.assertGreaterEqual(int(args[args.index("--max-filesize") + 1]), 65536)
            with patch.object(runtime, "storage", return_value=BytesIO(b"test")):
                runtime.stage(cfg, "model.safetensors")
            self.assertEqual((Path(tmp) / "model.safetensors").read_bytes(), b"test")
        mac = runtime.signature(cfg, "key", b"test")
        self.assertNotEqual(mac, runtime.signature(cfg, "other", b"test"))
        self.assertNotEqual(mac, runtime.signature(cfg, "key", b"bad!"))


@contextmanager
def server(handler: type[BaseHTTPRequestHandler]) -> Iterator[int]:
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as httpd:
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            yield httpd.server_port
        finally:
            httpd.shutdown()
            th.join()


class RelayTests(unittest.TestCase):
    def test_auth_stream_and_scope(self) -> None:
        class Fake(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.send_response(200 if "Authorization" not in self.headers else 400)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b"data: [DONE]\n\n")

            def log_message(self, *args) -> None:
                pass

        with server(Fake) as port:
            class Handler(runtime.Relay):
                token = "test"

            Handler.port = port
            with server(Handler) as proxy:
                for status in (503, 500):
                    Handler.startup_status = status
                    client = HTTPConnection("127.0.0.1", proxy, timeout=3)
                    client.request("GET", "/health", headers={"Authorization": "Bearer test"})
                    self.assertEqual(client.getresponse().status, status)
                    client.close()
                Handler.startup_status = 200
                for path, token, status in [("/health", "", 401), ("/admin", "test", 404),
                                            ("/v1/chat/completions", "test", 200)]:
                    client = HTTPConnection("127.0.0.1", proxy, timeout=3)
                    client.request("POST", path, b"{}", {"Authorization": f"Bearer {token}"})
                    result = client.getresponse()
                    self.assertEqual(result.status, status)
                    if status == 200:
                        self.assertEqual(result.read(), b"data: [DONE]\n\n")
                    client.close()
