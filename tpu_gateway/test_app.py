from datetime import datetime
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from .app import create_app
from .state import Lifecycle


class Memory:
    def __init__(self):
        self.data = {}

    def update(self, change):
        return change(self.data)


class LifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.adapter = Mock(model="test", revision="rev", token="worker-token")
        self.adapter.inspect.return_value = ("absent", "")
        self.now = datetime.fromisoformat("2026-01-15T13:00:00+00:00").timestamp()
        self.life = Lifecycle(Memory(), self.adapter, False, lambda: self.now)

    def start(self):
        self.assertTrue(self.life.request("warm")[2])
        self.assertFalse(self.life.request("warm")[2])
        self.assertEqual(self.life.tick(), "create")
        self.adapter.inspect.return_value = "queued", ""
        self.assertEqual(self.life.tick(), "starting")
        self.adapter.create.assert_called_once()
        self.adapter.inspect.return_value = ("ready", "10.0.0.1")
        self.assertEqual(self.life.tick(), "ready")

    def test_local_hours_and_daylight_saving(self):
        for date, start in (("2026-01-15", 13), ("2026-07-15", 12)):
            opening = datetime.fromisoformat(f"{date}T{start}:00:00+00:00").timestamp()
            for offset, expected in [(-1, False), (0, True), (16 * 3600, True),
                                     (18 * 3600 - 1, True), (18 * 3600, False)]:
                self.now = opening + offset
                self.assertEqual(self.life.status()["open_now"], expected)

    def test_dst_transition_nights(self):
        for utc, expected in [
            ("2026-03-08T06:59:59", True), ("2026-03-08T07:00:00", False),
            ("2026-11-01T05:30:00", True), ("2026-11-01T06:30:00", True),
            ("2026-11-01T07:00:00", False),
        ]:
            self.now = datetime.fromisoformat(utc + "+00:00").timestamp()
            self.assertEqual(self.life.status()["open_now"], expected, utc)

    def test_close_interrupts_worker_and_reopens(self):
        self.life.scheduled = True
        self.start()
        self.now += 18 * 3600 - 1
        self.life.request("chat", "stream")
        self.now += 1
        self.assertEqual(self.life.tick(), "delete")
        self.adapter.delete.assert_called_once()
        self.adapter.inspect.return_value = ("absent", "")
        self.assertEqual(self.life.tick(), "stopped")
        self.now += 6 * 3600
        self.assertEqual(self.life.tick(), "create")

    def test_close_before_submission(self):
        self.life.request("warm")
        self.now += 18 * 3600
        self.assertEqual(self.life.tick(), "stopped")
        self.adapter.create.assert_not_called()
        wake = Mock()
        with TestClient(create_app({"API_TOKEN": "test"}, self.life, wake)) as client:
            client.headers.update({"Authorization": "Bearer test"})
            body = {"model": "test", "messages": [{"role": "user", "content": "hi"}]}
            self.assertEqual(client.post("/warm").status_code, 403)
            self.assertEqual(client.post("/v1/chat/completions", json=body).status_code, 403)
            wake.assert_not_called()
            self.assertEqual(client.post("/stop").status_code, 202)

    def test_no_idle_shutdown_or_request_start(self):
        self.assertEqual(self.life.request("chat"), ("stopped", "", False))
        self.assertEqual(self.life.tick(), "stopped")
        self.adapter.create.assert_not_called()
        self.start()
        self.now += 17 * 3600
        self.assertEqual(self.life.tick(), "ready")
        self.adapter.delete.assert_not_called()

    def test_scheduled_worker_retries_after_backoff_and_respects_pause(self):
        self.life.scheduled = True
        self.assertEqual(self.life.tick(), "create")
        self.now += 1201
        self.assertEqual(self.life.tick(), "failed")
        self.now += 899
        self.assertEqual(self.life.tick(), "failed")
        self.now += 1
        self.assertEqual(self.life.tick(), "create")
        self.life.request("stop")
        self.assertEqual(self.life.tick(), "stopped")
        self.now += 3600
        self.assertEqual(self.life.tick(), "stopped")
        self.assertTrue(self.life.status()["paused"])

    def test_stop_pauses_chat_until_warm(self):
        self.start()
        self.life.request("chat", "abandoned")
        self.life.request("stop")
        self.assertEqual(self.life.tick(), "draining")
        self.adapter.delete.assert_not_called()
        self.now += 961
        self.assertEqual(self.life.tick(), "delete")
        self.adapter.inspect.return_value = ("absent", "")
        self.assertEqual(self.life.tick(), "stopped")
        self.assertTrue(self.life.status()["paused"])
        self.assertEqual(self.life.request("chat")[0], "paused")
        self.assertEqual(self.life.request("warm")[0], "starting")
        self.assertFalse(self.life.status()["paused"])

    def test_model_change_requires_draining(self):
        self.start()
        self.adapter.revision = "new"
        self.assertEqual(self.life.request("chat", "unused")[0], "stopping")
        self.assertEqual(self.life.tick(), "delete")

    def test_timeout(self):
        self.life.request("warm")
        self.life.tick()
        self.now += 1201
        self.adapter.inspect.return_value = ("queued", "")
        self.assertEqual(self.life.tick(), "delete")
        self.adapter.inspect.return_value = ("absent", "")
        self.assertEqual(self.life.tick(), "failed")
        self.assertEqual(self.life.tick(), "failed")
        self.adapter.create.assert_called_once()

    def test_duplicate_tick_while_creating(self):
        self.life.request("warm")
        self.adapter.create.side_effect = lambda: self.assertEqual(self.life.tick(), "busy")
        self.assertEqual(self.life.tick(), "create")
        self.assertEqual(self.life.tick(), "starting")
        self.adapter.create.assert_called_once()

    def test_unknown_creation_result_drains(self):
        self.life.request("warm")
        self.adapter.create.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.life.tick()
        self.adapter.inspect.return_value = ("queued", "")
        self.assertEqual(self.life.tick(), "delete")
        self.adapter.inspect.return_value = ("absent", "")
        self.assertEqual(self.life.tick(), "failed")
        self.adapter.create.assert_called_once()

    def test_gateway(self):
        wake = Mock()
        body = {"model": "test", "messages": [{"role": "user", "content": "hi"}]}
        headers = {"Authorization": "Bearer test-token"}
        env = dict(API_TOKEN="test-token", CALLER_EMAIL="caller", SERVICE_URL="https://example.org")
        relay = Mock()
        app = create_app(env, self.life, wake, httpx.MockTransport(relay))
        route = "/v1/chat/completions"
        with TestClient(app) as client:
            self.assertEqual(client.get("/status").status_code, 401)
            client.headers.update(headers)
            self.assertEqual(client.get("/v1/models").json()["data"][0]["id"], "test")
            self.assertEqual(client.post(route, json={}).status_code, 400)
            self.assertEqual(client.post(route, json={**body, "chat_template": "bad"}).status_code, 400)
            wake.assert_not_called()
            cold = client.post(route, json=body)
            self.assertEqual(cold.status_code, 503)
            self.assertIn("retry-after", cold.headers)
            wake.assert_not_called()
            self.assertEqual(client.post("/warm").status_code, 202)
            wake.assert_called_once()
            with patch("tpu_gateway.app.id_token.verify_oauth2_token") as verify:
                verify.return_value = {"email": "attacker", "email_verified": True}
                self.assertEqual(client.post("/internal/tick").status_code, 403)
                verify.return_value = {"email": "caller", "email_verified": True}
                self.assertEqual(client.post("/internal/tick").json()["action"], "create")
                self.adapter.inspect.return_value = ("ready", "10.0.0.1")
                self.assertEqual(client.post("/internal/tick").json()["action"], "ready")
            event = b"data: response\n\ndata: [DONE]\n\n"
            relay.return_value = httpx.Response(200, content=event, headers={"Content-Type": "text/event-stream"})
            self.assertEqual(client.post(route, json={**body, "stream": True}).content, event)
            forwarded = relay.call_args.args[0]
            self.assertEqual(str(forwarded.url), "http://10.0.0.1:8081/v1/chat/completions")
            self.assertEqual(forwarded.headers["authorization"], "Bearer worker-token")
            self.assertEqual(self.life.status()["active_requests"], 0)
            relay.return_value = httpx.Response(400, json={"error": "bad"})
            self.assertEqual(client.post(route, json=body).status_code, 400)
            relay.side_effect = httpx.ConnectError("unreachable")
            self.assertEqual(client.post(route, json=body).status_code, 503)
            self.assertEqual(self.life.status()["active_requests"], 0)
