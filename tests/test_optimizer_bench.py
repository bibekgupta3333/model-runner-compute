import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from optimizer import CLOUD, Proxy
from scripts.optimizer_bench import pair


class Stream(BaseHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(body)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b'data: {"choices":[{"delta":{"content":"hello"}}]}\n\n'
                         b'data: {"choices":[{"delta":{"content":" world"},"finish_reason":"stop"}]}\n\n'
                         b'data: {"choices":[],"usage":{"prompt_tokens":18,"completion_tokens":2}}\n\n'
                         b'data: [DONE]\n\n')


class OptimizerBenchTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.upstream = ThreadingHTTPServer(("127.0.0.1", 0), Stream)
        self.upstream.requests = []
        cloud = f"http://127.0.0.1:{self.upstream.server_port}"
        self.proxy = Proxy(0, cloud, "backend", "test", Path(tmp.name))
        for server in (self.upstream, self.proxy):
            thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

    def test_real_proxy_pairs_use_distinct_prompts_and_no_cached_decode(self) -> None:
        for _ in range(2):
            result = pair(self.proxy.server_port, "test", CLOUD)
            self.assertTrue(result["verified_hit"])
            self.assertEqual(result["first"]["prompt_tokens"], 18)
            self.assertEqual(result["second"]["output_tokens"], 2)
            self.assertEqual(result["second"]["route"], "aws")
            self.assertIsNone(result["second"]["decode_tokens_per_s"])
            self.assertIsNone(result["second"]["tokens_per_s"])
            self.assertNotIn("hello", json.dumps(result))
        a, b = self.upstream.requests
        self.assertNotEqual(a["messages"], b["messages"])
        self.assertTrue(a["stream_options"]["include_usage"])

    def test_no_cache_and_auth_failure(self) -> None:
        self.proxy.cache = None
        self.assertFalse(pair(self.proxy.server_port, "test", CLOUD)["verified_hit"])
        with self.assertRaisesRegex(RuntimeError, "401"):
            pair(self.proxy.server_port, "wrong", CLOUD)

    @patch("scripts.optimizer_bench.sample")
    def test_detects_mismatched_stream(self, sample) -> None:
        sample.side_effect = [({"cache": "miss", "route": "aws"}, b"a"),
                              ({"cache": "hit", "route": "aws"}, b"b")]
        self.assertFalse(pair(self.proxy.server_port, "test", CLOUD)["verified_hit"])
