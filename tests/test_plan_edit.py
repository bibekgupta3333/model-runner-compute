import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from scripts import plan_edit


class PlanEditTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "private.py"
        self.path.write_text('legacy.get("private input")\n')
        token = Path(folder.name) / "client.token"
        token.write_text("test-only\n")
        self.intent = "Change legacy.get to client.fetch"
        self.reply = '{"old":"legacy.get","new":"client.fetch"}'
        self.status = 200
        test = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_POST(self) -> None:
                test.request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.endpoint = self.path
                test.auth = self.headers.get("Authorization")
                choice = {"finish_reason": "stop", "message": {"content": test.reply}}
                self.send_response(test.status)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [choice]}).encode())

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        for name, value in (("TOKEN", token), ("PORT", server.server_port)):
            mocked = patch.object(plan_edit, name, value)
            mocked.start()
            self.addCleanup(mocked.stop)

    def test_previews_without_uploading_source(self) -> None:
        with patch("sys.argv", ["plan_edit.py", str(self.path), self.intent]), \
                patch("sys.stdout", new_callable=io.StringIO) as out, patch("sys.stderr"):
            plan_edit.main()
        self.assertIn('+client.fetch("private input")', out.getvalue())
        self.assertEqual(self.path.read_text(), 'legacy.get("private input")\n')
        self.assertEqual(self.auth, "Bearer test-only")
        self.assertEqual(self.endpoint, "/v1/chat/completions")
        self.assertEqual(self.request["messages"][-1]["content"], self.intent)
        self.assertNotIn("private", json.dumps(self.request))

    def test_bad_rule_and_http_error(self) -> None:
        self.reply = '{"old":"x","new":"run()"}'
        with self.assertRaisesRegex(ValueError, "valid call migration"):
            plan_edit.plan(self.intent)
        self.status = 401
        with self.assertRaisesRegex(ValueError, "401"):
            plan_edit.plan(self.intent)

    def test_rejects_long_input(self) -> None:
        with self.assertRaises(ValueError):
            plan_edit.plan("x" * 513)
