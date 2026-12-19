"""Exercise the Mac deployment CLI without cloud credentials or subprocesses."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import tpu


class TpuCliTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        paths = patch.multiple(tpu, PRIVATE=folder, TOKEN=folder / "client.token",
                               CONFIG=folder / "mac.auto.tfvars.json")
        paths.start()
        self.addCleanup(paths.stop)
        tpu.save(tpu.CONFIG, json.dumps(dict(project_id="demo", name="runner-tpu",
                                            model="qwen3-coder-30b", provisioning="flex")))

    def test_overlay_uses_profile_and_keeps_key_separate(self) -> None:
        tpu.save(tpu.TOKEN, "private-value")
        tpu.overlay("https://example.org", "qwen3-0.6b")
        path = tpu.PRIVATE / "opencode.json"
        self.assertNotIn("private-value", path.read_text())
        self.assertEqual(json.loads(path.read_text())["model"], "gcp-tpu/qwen3-0.6b")
        self.assertEqual(tpu.TOKEN.stat().st_mode & 0o777, 0o600)

    def test_deploy_guards(self) -> None:
        for flag in (["--project", "other"], ["--name", "other"], ["--max-minutes", "0"]):
            with patch("sys.argv", ["tpu.py", "deploy", *flag]), patch.object(tpu, "run") as run:
                with self.assertRaises(SystemExit):
                    tpu.main()
                run.assert_not_called()

    def test_destroy_requires_matching_confirmation_and_state(self) -> None:
        for confirm, bucket in [("demo/other", "demo-runner-tpu-models"),
                                ("demo/runner-tpu", "unrelated")]:
            with patch("sys.argv", ["tpu.py", "destroy", "--confirm", confirm]), \
                    patch.object(tpu, "outputs", return_value={"bucket": bucket}), \
                    patch.object(tpu, "run") as run:
                with self.assertRaises(SystemExit):
                    tpu.main()
                run.assert_not_called()

    def test_stop_waits_until_paused_and_absent(self) -> None:
        with patch.object(tpu.time, "sleep"), patch.object(tpu, "api", side_effect=[
                {"state": "stopping"}, {"state": "stopped", "paused": True}]) as api:
            tpu.stop("https://example.org")
            self.assertEqual(api.call_count, 2)

    def test_ask_checks_ready_and_selects_configured_model(self) -> None:
        with patch("sys.argv", ["tpu.py", "ask", "Hello"]), \
                patch.object(tpu, "outputs", return_value={"url": "https://example.org"}), \
                patch.object(tpu, "api", return_value={"state": "ready"}) as api, \
                patch.object(tpu.subprocess, "run") as run:
            tpu.main()
            api.assert_called_once_with("https://example.org", "/status")
            command = run.call_args.args[0]
            self.assertIn("gcp-tpu/qwen3-coder-30b", command)
            self.assertEqual(command[-1], "Hello")

    def test_destroy_aborts_before_purge_if_stop_fails(self) -> None:
        with patch("sys.argv", ["tpu.py", "destroy", "--confirm", "demo/runner-tpu"]), \
                patch.object(tpu, "outputs", return_value={"url": "https://example.org",
                                                         "bucket": "demo-runner-tpu-models"}), \
                patch.object(tpu, "credentials"), patch.object(tpu, "stop", side_effect=TimeoutError), \
                patch.object(tpu, "run") as run:
            with self.assertRaises(TimeoutError):
                tpu.main()
            run.assert_not_called()
            self.assertTrue(tpu.CONFIG.exists())
