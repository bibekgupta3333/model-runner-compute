import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import deploy


class DeploymentTests(unittest.TestCase):
    def test_routing(self) -> None:
        self.assertEqual(deploy.select("qwen3-coder-30b")[0], "colibri")
        self.assertEqual(deploy.select("qwen3-coder-30b", "ollama")[1], "qwen3-coder:30b")
        self.assertEqual(deploy.select("Qwen/Qwen2.5-Coder-1.5B-Instruct")[0], "sglang")
        for model in ("unknown", "qwen2.5:0.5b"):
            with self.assertRaises(ValueError):
                deploy.select(model, "sglang")

    def test_controller_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {}, clear=True):
            path = Path(temp) / "key"
            path.touch()
            path.with_suffix(".pub").write_text("public test key")
            os.environ.update(SSH_KEY=str(path), CLIENT_CIDR="192.0.2.1/32", GATEWAY="false")
            for cloud in deploy.REGIONS:
                config = deploy.variables(cloud, {"project_id": "demo"} if cloud == "gcp" else {})
                self.assertEqual(config["region"], deploy.REGIONS[cloud])
                self.assertFalse(config["gateway"])
                self.assertEqual(config["ssh_public_key"], "public test key")
            os.environ["CLIENT_CIDR"] = "0.0.0.0/0"
            with self.assertRaises(ValueError):
                deploy.variables("aws", {})

    def test_bundle_is_explicit(self) -> None:
        for name in deploy.FILES:
            self.assertTrue(Path(name).is_file())
            self.assertFalse(any(p in name for p in ("private", ".env", "tfstate", ".deployment")))

    def test_shutdown(self) -> None:
        with self.assertRaises(ValueError):
            deploy.power("aws", "stop", {}, {"spot": True, "instance_id": "test"})
        with patch.dict(os.environ, ARM_SUBSCRIPTION_ID="sub"):
            cmd = deploy.power("azure", "stop", {}, {"instance_id": "vm", "resource_group": "group"})
            self.assertIn("deallocate", cmd)
        with patch.dict(os.environ, {"CLOUD": "aws"}, clear=True), patch("deploy.sp.run") as run:
            with self.assertRaises(ValueError):
                deploy.main("destroy")
            run.assert_not_called()
