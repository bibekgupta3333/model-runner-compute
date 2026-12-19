"""Manage exactly one named Cloud TPU worker, including its Flex-start queue."""
import hashlib
import hmac
import ipaddress
import json
import logging
import os

import google.auth
from google.auth.transport.requests import AuthorizedSession
import httpx

from .worker import profiles, startup_script, validate_profile


class Adapter:
    def __init__(self, session=None):
        env = os.environ
        self.name = env["STACK_NAME"] + "-worker"
        self.model = env["MODEL"]
        self.mode = env["PROVISIONING"]
        if self.mode not in ("flex", "on-demand"):
            raise ValueError("Unknown provisioning mode")
        profile = profiles()[self.model]
        validate_profile(self.model, profile)
        self.minutes = int(env["MAX_MINUTES"])
        self.parent = f"projects/{env['PROJECT_ID']}/locations/{env['ZONE']}"
        self.numeric_parent = f"projects/{env['PROJECT_NUMBER']}/locations/{env['ZONE']}"
        self.base = f"https://tpu.googleapis.com/v2alpha1/{self.parent}"
        self.queue = f"queuedResources/{self.name}"
        self.node = f"nodes/{self.name}"
        self.owner = hashlib.sha256(f"{self.parent}/{self.name}".encode()).hexdigest()[:24]

        def derive(label: str) -> str:
            return hmac.new(env["WORKER_SECRET"].encode(), f"{self.owner}:{label}".encode(),
                            hashlib.sha256).hexdigest()

        self.token = derive("worker")
        self.script = startup_script(self.model, env["BUCKET"], self.token, self.minutes,
                                     cache_key=derive("compiler"))
        version = json.dumps([profile, self.mode, self.script], sort_keys=True)
        self.revision = hashlib.sha256(version.encode()).hexdigest()[:32]
        if session is None:
            credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            session = AuthorizedSession(credentials)
        self.session = session

    def _call(self, method: str, resource: str, **kwargs) -> dict | None:
        result = self.session.request(method, f"{self.base}/{resource}", timeout=15, **kwargs)
        if result.status_code == 404 and method in ("GET", "DELETE"):
            return None
        if result.status_code == 409 and method == "POST":
            return None  # Reconcile the existing resource and validate ownership on the next tick.
        if not result.ok:
            # Neither payload nor raw error is safe to log (startup metadata contains secrets).
            logging.error("TPU %s %s returned %s", method, resource, result.status_code)
            raise RuntimeError(f"Cloud TPU API HTTP {result.status_code}")
        return result.json()

    def _resources(self) -> tuple[dict | None, dict | None]:
        queue = self._call("GET", self.queue)
        node = self._call("GET", self.node)
        specs = queue["tpu"]["nodeSpec"] if queue else []
        # Google canonicalizes the requested project ID to its numeric project number.
        parents = {self.parent, self.numeric_parent}
        if queue and (len(specs) != 1 or specs[0].get("nodeId") != self.name
                      or specs[0].get("parent") not in parents):
            raise RuntimeError("Unexpected TPU queue contents")
        for resource in ([node] if node else []) + [spec["node"] for spec in specs]:
            if resource.get("labels", {}).get("runner_owner") != self.owner:
                raise RuntimeError("Refusing to manage an unrelated TPU")
        return queue, node

    def inspect(self) -> tuple[str, str]:
        queue, node = self._resources()
        if not queue and not node:
            return "absent", ""
        phase = queue["state"]["state"] if queue else ""
        if phase == "DELETING" or (node and node["state"] == "DELETING"):
            return "deleting", ""
        if phase in ("FAILED", "SUSPENDED", "SUSPENDING"):
            return "failed", ""
        spec = node or queue["tpu"]["nodeSpec"][0]["node"]
        if spec["labels"].get("runner_version") != self.revision:
            return "failed", ""
        if not node:
            return "queued", ""
        if node["state"] in ("STOPPED", "STOPPING", "TERMINATED", "PREEMPTED", "ERROR"):
            return "failed", ""
        if (node["state"] != "READY" or not node.get("networkEndpoints")
                or not node["networkEndpoints"][0].get("ipAddress")):
            return "starting", ""
        ip = ipaddress.IPv4Address(node["networkEndpoints"][0]["ipAddress"])
        if ip not in ipaddress.ip_network("10.82.0.0/24"):
            raise RuntimeError("Unexpected TPU address")
        try:
            health = httpx.get(f"http://{ip}:8081/health", timeout=3, trust_env=False,
                               headers={"Authorization": f"Bearer {self.token}"})
            if health.status_code == 200:
                return "ready", str(ip)
            if health.status_code in (401, 403, 500):
                return "failed", ""
        except httpx.TransportError:
            pass
        return "starting", ""

    def create(self) -> None:
        if any(self._resources()):
            return
        env = os.environ
        project = env["PROJECT_ID"]
        node = {
            "acceleratorType": "v5litepod-4", "runtimeVersion": "v2-alpha-tpuv5-lite",
            "networkConfig": {
                "network": f"projects/{project}/global/networks/{env['NETWORK']}",
                "subnetwork": f"projects/{project}/regions/{env['REGION']}/subnetworks/{env['SUBNETWORK']}",
                "enableExternalIps": True,
            },
            "tags": [env["TPU_TAG"]],
            "labels": {"runner_owner": self.owner, "runner_version": self.revision},
            "serviceAccount": {"email": env["TPU_SERVICE_ACCOUNT"],
                               "scope": ["https://www.googleapis.com/auth/devstorage.read_write"]},
            "metadata": {"startup-script": self.script, "block-project-ssh-keys": "true"},
        }
        if self.mode == "flex":
            self._call("POST", "queuedResources", params={"queuedResourceId": self.name}, json={
                "tpu": {"nodeSpec": [{"parent": self.parent, "nodeId": self.name, "node": node}]},
                "provisioningModel": "FLEX_START",
                "runDuration": {"maxRunDuration": f"{self.minutes * 60}s"},
                "queueingPolicy": {"validUntilDuration": "900s"},
            })
        else:
            self._call("POST", "nodes", params={"nodeId": self.name}, json=node)

    def delete(self) -> None:
        queue, node = self._resources()
        if queue:
            self._call("DELETE", self.queue, params={"force": "true"})
        elif node:
            self._call("DELETE", self.node)
