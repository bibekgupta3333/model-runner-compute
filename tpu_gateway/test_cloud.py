"""Exercise Cloud TPU REST requests without credentials or cloud access."""
import os
import unittest
from unittest.mock import Mock, patch

import httpx

from .cloud import Adapter


def response(status: int, body: dict | None = None) -> Mock:
    result = Mock(status_code=status, ok=status < 400)
    result.json.return_value = body
    return result


class AdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        env = patch.dict(os.environ, {
            "STACK_NAME": "test-stack", "MODEL": "qwen3-coder-30b", "PROVISIONING": "flex",
            "PROJECT_NUMBER": "123", "WORKER_SECRET": "b" * 64,
            "MAX_MINUTES": "120", "PROJECT_ID": "test-project", "ZONE": "us-west4-a",
            "REGION": "us-west4", "API_TOKEN": "client-" + "a" * 48, "BUCKET": "test-models",
            "NETWORK": "test-net", "SUBNETWORK": "test-subnet", "TPU_TAG": "test-worker",
            "TPU_SERVICE_ACCOUNT": "worker@test-project.iam.gserviceaccount.com",
        })
        env.start()
        self.addCleanup(env.stop)
        self.session = Mock()
        self.adapter = Adapter(self.session)
        self.labels = {"runner_owner": self.adapter.owner, "runner_version": self.adapter.revision}
        self.node = {"labels": self.labels, "state": "READY",
                     "networkEndpoints": [{"ipAddress": "10.82.0.5"}]}
        self.spec = {"nodeId": "test-stack-worker", "parent": self.adapter.parent,
                     "node": {"labels": self.labels}}
        self.queue = {"tpu": {"nodeSpec": [self.spec]}, "state": {"state": "ACTIVE"}}
        health = patch("tpu_gateway.cloud.httpx.get")
        self.health = health.start()
        self.addCleanup(health.stop)

    def resources(self, queue: dict | None, node: dict | None, *additional: Mock) -> None:
        self.session.request.reset_mock()
        self.session.request.side_effect = [
            response(200 if queue else 404, queue), response(200 if node else 404, node),
            *additional,
        ]

    def test_flex_request_and_worker_isolation(self) -> None:
        self.resources(None, None, response(200))
        self.adapter.create()
        call = self.session.request.call_args
        self.assertEqual(call.args, ("POST", self.adapter.base + "/queuedResources"))
        self.assertEqual(call.kwargs["params"], {"queuedResourceId": "test-stack-worker"})
        body = call.kwargs["json"]
        self.assertEqual(body["provisioningModel"], "FLEX_START")
        self.assertEqual(body["runDuration"]["maxRunDuration"], "7200s")
        self.assertEqual(body["queueingPolicy"]["validUntilDuration"], "900s")
        spec, = body["tpu"]["nodeSpec"]
        self.assertEqual(spec["parent"], "projects/test-project/locations/us-west4-a")
        self.assertEqual(spec["nodeId"], "test-stack-worker")
        node = spec["node"]
        self.assertEqual(node["acceleratorType"], "v5litepod-4")
        self.assertEqual(node["labels"], self.labels)
        self.assertEqual(node["tags"], ["test-worker"])
        self.assertEqual(node["networkConfig"]["subnetwork"],
                         "projects/test-project/regions/us-west4/subnetworks/test-subnet")
        self.assertEqual(node["serviceAccount"]["email"], os.environ["TPU_SERVICE_ACCOUNT"])
        self.assertNotIn(os.environ["API_TOKEN"], str(body))
        self.assertNotEqual(self.adapter.token, os.environ["API_TOKEN"])

    def test_on_demand_uses_named_node_and_distinct_revision(self) -> None:
        os.environ.update(PROVISIONING="on-demand", MODEL="qwen3-0.6b")
        adapter = Adapter(self.session)
        self.assertNotEqual(adapter.revision, self.adapter.revision)
        self.assertEqual(adapter.owner, self.adapter.owner)
        self.resources(None, None, response(200))
        adapter.create()
        call = self.session.request.call_args
        self.assertEqual(call.args, ("POST", adapter.base + "/nodes"))
        self.assertEqual(call.kwargs["params"], {"nodeId": "test-stack-worker"})
        self.assertNotIn("provisioningModel", call.kwargs["json"])
        self.assertEqual(call.kwargs["json"]["labels"]["runner_version"], adapter.revision)

    def test_conflict_is_reconciled_without_duplicate_create(self) -> None:
        self.resources(None, None, response(409))
        self.adapter.create()
        self.resources(self.queue, None)
        self.adapter.create()
        self.assertEqual(self.session.request.call_count, 2)
        self.resources(self.queue, None)
        self.assertEqual(self.adapter.inspect(), ("queued", ""))

    def test_delete_selects_only_owned_resources(self) -> None:
        for queue, node, target in ((self.queue, self.node, self.adapter.queue),
                                    (self.queue, None, self.adapter.queue),
                                    (None, self.node, self.adapter.node)):
            self.resources(queue, node, response(404))
            self.adapter.delete()
            call = self.session.request.call_args
            self.assertEqual(call.args, ("DELETE", self.adapter.base + "/" + target))
            self.assertEqual(call.kwargs.get("params"), {"force": "true"} if queue else None)
        self.resources(None, None)
        self.adapter.delete()
        self.assertEqual(self.session.request.call_count, 2)

    def test_numeric_project_and_pending_network(self) -> None:
        parent = "projects/123/locations/us-west4-a"
        self.queue["name"] = f"{self.adapter.parent}/{self.adapter.queue}"
        self.spec["parent"] = parent
        self.resources(self.queue, dict(self.node, networkEndpoints=[{}]))
        self.assertEqual(self.adapter.inspect(), ("starting", ""))
        self.spec["parent"] = "projects/456/locations/us-west4-a"
        self.resources(self.queue, self.node)
        with self.assertRaises(RuntimeError):
            self.adapter.delete()

    def test_refuse_foreign_node_or_unexpected_queue_even_if_other_is_owned(self) -> None:
        foreign = {"labels": {"runner_owner": "another-stack"}}
        for specs, node in (([self.spec], foreign), ([dict(self.spec, node=foreign)], self.node),
                            ([dict(self.spec, nodeId="other")], self.node),
                            ([self.spec, self.spec], None), ([], self.node)):
            self.resources({"tpu": {"nodeSpec": specs}}, node)
            with self.assertRaises(RuntimeError):
                self.adapter.delete()
            self.assertEqual(self.session.request.call_count, 2)

    def test_health_only_checks_ready_nodes_in_worker_subnet(self) -> None:
        for node, state in ((None, "absent"), (dict(self.node, state="CREATING"), "starting"),
                            (dict(self.node, state="DELETING"), "deleting"),
                            (dict(self.node, state="PREEMPTED"), "failed"),
                            (dict(self.node, labels=dict(self.labels, runner_version="old")), "failed")):
            self.resources(None, node)
            self.assertEqual(self.adapter.inspect(), (state, ""))
        self.resources(None, dict(self.node, networkEndpoints=[{"ipAddress": "169.254.169.254"}]))
        with self.assertRaises(RuntimeError):
            self.adapter.inspect()
        self.health.assert_not_called()

    def test_health_waits_for_boot_and_forwards_only_worker_token(self) -> None:
        self.health.side_effect = [httpx.ConnectTimeout("booting"), response(503),
                                   response(401), response(500), response(200)]
        for expected in ("starting", "starting", "failed", "failed", "ready"):
            self.resources(self.queue, self.node)
            self.assertEqual(self.adapter.inspect(), (expected, "10.82.0.5" if expected == "ready" else ""))
        self.health.assert_called_with("http://10.82.0.5:8081/health", timeout=3, trust_env=False,
                                       headers={"Authorization": "Bearer " + self.adapter.token})

    def test_api_failures_are_sanitized(self) -> None:
        error = response(403, {"error": self.adapter.token})
        error.text = self.adapter.token
        self.resources(None, None, error)
        with self.assertLogs(level="ERROR") as logs, self.assertRaisesRegex(RuntimeError, "403") as exc:
            self.adapter.create()
        self.assertNotIn(self.adapter.token, str(exc.exception) + str(logs.output))
