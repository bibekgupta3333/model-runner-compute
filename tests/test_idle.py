import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import idle


class IdleTests(unittest.TestCase):
    def test_monitoring_error_clears_previous_sample(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state"
            path.write_text("{}")
            with (patch.object(idle, "STATE", path), patch("sys.argv", ["idle", "--minutes", "2"]),
                  patch.object(idle, "command", side_effect=OSError) as command,
                  patch("builtins.print")):
                self.assertEqual(idle.main(), 1)
                self.assertFalse(path.exists())
                self.assertEqual(command.call_count, 1)

    def test_activity_and_gaps_reset_timer(self) -> None:
        prev = idle.sample({}, {"runner": 1}, False, 100)
        self.assertEqual(idle.sample(prev, {"runner": 1}, False, 160)["since"], 100)
        for traffic, active, now in [({"runner": 2}, False, 160), ({"runner": 1}, True, 160),
                                     ({"runner": 1}, False, 300), ({"new": 1}, False, 160)]:
            self.assertEqual(idle.sample(prev, traffic, active, now)["since"], now)

    def test_socket_directions(self) -> None:
        for port in idle.PORTS:
            for ends in (f"127.0.0.1:{port} 127.0.0.1:12345", f"[::1]:12345 [::1]:{port}"):
                with patch.object(idle, "command", return_value="0 0 " + ends):
                    self.assertTrue(idle.connected())

    def test_poweroff_requires_recheck_and_opt_in(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state"
            path.write_text(json.dumps({"checked": 240, "since": 0, "traffic": {"runner": 1}}))
            with (patch.object(idle, "STATE", path), patch.object(idle.time, "monotonic", return_value=300),
                  patch.object(idle, "connected", return_value=False) as sockets,
                  patch.object(idle, "counters", return_value={"runner": 1}),
                  patch.object(idle, "command") as command, patch("builtins.print")):
                idle.check(5, True)
                command.assert_not_called()
                sockets.side_effect = [False, True]
                idle.check(5, False)
                command.assert_not_called()
                self.assertEqual(json.loads(path.read_text())["since"], 300)
                sockets.side_effect = None
                idle.time.monotonic.return_value = 360
                idle.check(1, False)
                command.assert_called_once_with("systemctl", "poweroff")
