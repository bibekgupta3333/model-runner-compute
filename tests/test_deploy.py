import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import deploy


class DeploymentTests(unittest.TestCase):
    @patch.dict(os.environ, {"PROJECT_ID": "demo"}, clear=True)
    def test_gcp_rejects_stale_settings(self) -> None:
        for config in ({"instance_type": "c4-highmem-8"}, {"disk_gb": 200}):
            with self.assertRaisesRegex(ValueError, "GCP requires"):
                deploy.variables("gcp", config)

    @patch.dict(os.environ, {"CLOUD": "gcp", "HOST": "192.0.2.1", "SSH_KEY": "key",
                             "KNOWN_HOSTS": "hosts"}, clear=True)
    @patch("deploy.upload")
    @patch("deploy.sp.check_output")
    @patch("deploy.sp.run")
    def test_gcp_release_checks_type(self, run, output, upload) -> None:
        run.return_value.returncode = 0
        output.return_value = "machineTypes/c4-highmem-8"
        with self.assertRaisesRegex(ValueError, "GCP releases require"):
            deploy.main("release")
        upload.assert_not_called()
        output.return_value = "machineTypes/n4-custom-12-256000-ext"
        deploy.main("release")
        upload.assert_called_once()

    @patch.dict(os.environ, {}, clear=True)
    def test_aws_rejects_other_sizes(self) -> None:
        with self.assertRaisesRegex(ValueError, "r8i.2xlarge"):
            deploy.variables("aws", {"instance_type": "t3.large"})
        os.environ.update(INSTANCE_TYPE="r7i.2xlarge", SPOT="true")
        with self.assertRaisesRegex(ValueError, "r8i.2xlarge"):
            deploy.variables("aws", {})

    @patch.dict(os.environ, {"CLOUD": "aws", "HOST": "192.0.2.1", "SSH_KEY": "key",
                             "KNOWN_HOSTS": "hosts"}, clear=True)
    @patch("deploy.upload")
    @patch("deploy.sp.check_output")
    @patch("deploy.sp.run")
    def test_aws_release_checks_hardware(self, run, output, upload) -> None:
        run.return_value.returncode = 0
        for output.return_value in ("r7i.2xlarge\n8", "r8i.2xlarge\n4"):
            with self.assertRaisesRegex(ValueError, "r8i.2xlarge"):
                deploy.main("release")
        upload.assert_not_called()
        output.return_value = "r8i.2xlarge\n8"
        deploy.main("release")
        upload.assert_called_once()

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
                if cloud == "aws":
                    self.assertEqual(config["instance_type"], "r8i.2xlarge")
                if cloud == "gcp":
                    self.assertEqual(config["instance_type"], "n4-custom-12-256000-ext")
                    self.assertEqual(config["disk_gb"], 500)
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
