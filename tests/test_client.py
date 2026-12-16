import json
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError

from client import complete


class StubHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.path = self.path
        self.server.payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(self.server.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(self.server.body)

    def log_message(self, *args):
        pass


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), StubHandler)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, body, status=200):
        self.server.status = status
        self.server.body = body
        return complete("example:1b", self.server.server_port, "Hello!")

    @patch.dict("os.environ", {"http_proxy": "http://127.0.0.1:1", "no_proxy": ""})
    def test_chat_completion(self):
        reply = self.request(b'{"choices":[{"message":{"content":" Hi! "}}]}')
        self.assertEqual(reply, "Hi!")
        self.assertEqual(self.server.path, "/v1/chat/completions")
        payload = self.server.payload
        self.assertEqual(payload["model"], "example:1b")
        self.assertEqual(payload["messages"], [{"role": "user", "content": "Hello!"}])
        self.assertIs(payload.get("stream", False), False)
        self.assertEqual(payload["max_tokens"], 128)

    def test_invalid_port(self):
        for port in (0, 65536):
            with self.assertRaises(ValueError):
                complete("example:1b", port, "Hello!")

    def test_invalid_response(self):
        for body in (
            b"invalid JSON",
            b'{"choices":[]}',
            b'{"choices":[{"message":{"content":null}}]}',
            b'{"choices":[{"message":{"content":"  "}}]}',
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.request(body)

    def test_http_error(self):
        with self.assertRaises(HTTPError) as error:
            self.request(b'{"error":"model unavailable"}', status=404)
        self.addCleanup(error.exception.close)
        self.assertEqual(error.exception.code, 404)
