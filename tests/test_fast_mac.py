import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.fast_mac import command, TOKEN
from scripts.quick_bench import check, conversation, test_command_ok as command_ok
from scripts.quick_checks import checked_code, needs_check


class QuickTests(unittest.TestCase):
    def test_repository_command(self) -> None:
        self.assertTrue(command_ok("make test runs the tests in `tests/`."))
        self.assertFalse(command_ok("Navigate to the `tests/` directory and run make test"))
        self.assertFalse(command_ok("cd tests && make test"))
        self.assertFalse(command_ok("make test starts the service"))

    def test_conversation_detects_repeated_greetings(self) -> None:
        event = json.dumps(dict(sessionID="same", type="text", part={"text": "Hello!"}))
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, event)) as run, \
                patch("builtins.print"):
            self.assertFalse(conversation())
        self.assertEqual(run.call_count, 5)
        self.assertNotIn("--session", run.call_args_list[0].args[0])
        for call in run.call_args_list[1:]:
            self.assertEqual(call.args[0][-3:-1], ["--session", "same"])

    def test_quick_isolates_stdin_and_keeps_global_instructions(self) -> None:
        def launch(args, *, env, stdin):
            self.assertIs(stdin, subprocess.DEVNULL)
            self.assertIn("--standalone", args)
            self.assertEqual(args[-2:], ["--", "Explain iterators"])
            path = Path(env["XDG_CONFIG_HOME"]) / "opencode" / "AGENTS.md"
            self.assertEqual(path.read_text(), "Keep this instruction")
            return subprocess.CompletedProcess(args, 0)

        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "opencode"
            config.mkdir()
            (config / "AGENTS.md").write_text("Keep this instruction")
            with patch.dict(os.environ, XDG_CONFIG_HOME=temp), \
                    patch("scripts.fast_mac.ready", return_value=True), \
                    patch("subprocess.run", side_effect=launch), \
                    patch("sys.argv", ["quick", "Explain iterators"]):
                self.assertEqual(runpy.run_path("quick")["main"](), 0)

    def test_auth_cpu_and_agent_scope(self) -> None:
        args = command()
        for flag, expected in (("--host", "127.0.0.1"), ("--device", "none"),
                               ("-ngl", "0"), ("--temp", "0"), ("--api-key-file", str(TOKEN))):
            self.assertEqual(args[args.index(flag) + 1], expected)
        profile = json.loads(Path("scripts/opencode-fast.json").read_text())
        self.assertTrue(profile["agent"]["runner-fast"]["prompt"].startswith("You are Runner-Fast"))
        self.assertNotIn("default_agent", profile)
        self.assertEqual(profile["agent"]["runner-fast"]["permission"], {"*": "deny"})
        self.assertEqual(profile["provider"]["mac-cpu"]["options"]["baseURL"],
                         "http://127.0.0.1:8082/v1")

    def test_only_explicit_python_example(self) -> None:
        self.assertTrue(needs_check("Write a Python function with an assertion."))
        self.assertFalse(needs_check("Write a Python function with an assertion inside it."))
        self.assertFalse(needs_check("Explain an assertion."))
        self.assertFalse(needs_check("Write a Rust function with an assertion."))

    def test_validate_structure_and_arithmetic(self) -> None:
        question = "Write a Python function called combine with an assertion"
        code = "def combine(a,b): return a+b\nassert combine(2,3) == 5"
        self.assertEqual(checked_code("```python\n" + code + "\n```", question), code)
        self.assertTrue(check(code, "combine"))
        for bad in ("def combine(:", "def combine(a,b): return a+b",
                    "def combine(a,b): assert a+b==42; return a+b",
                    code.replace("combine", "another"), code.replace("combine(2,3)", "42")):
            self.assertIsNone(checked_code(bad, question))
        for bad in (code.replace("5", "8"), code.replace("+", "-"), code + "\nraise Exception"):
            self.assertFalse(check(bad, "combine"))
