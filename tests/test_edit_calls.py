import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import edit_calls


class CallTests(unittest.TestCase):
    def test_edits_only_exact_calls(self) -> None:
        source = (
            's = "π legacy.get(1)"; x = legacy.get(legacy.get(2))  # legacy.get(3)\r\n'
            'alias = legacy.get\r\n'
            'other.legacy.get(); legacy.getter(); legacy .get(1)'
        )
        updated, count = edit_calls.transform(source, "legacy.get", "client.fetch")
        self.assertEqual(count, 2)
        self.assertEqual(updated, source.replace("legacy.get(legacy.get", "client.fetch(client.fetch"))

    def test_rejects_bad_rules(self) -> None:
        for rule in ('{}', '[]', '{"old":"x","new":"x"}', '{"old":1,"new":"z"}',
                     '{"old":"x","new":"y","extra":1}', '{"old":"x","new":"y","new":"z"}',
                     '{"old":"x","new":"run()"}', '{"old":"x","new":"class.y"}'):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                edit_calls.parse_rule(rule)

    def test_preview_and_apply(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "example.py"
            data = b'\xef\xbb\xbf# comment\r\nold()'
            path.write_bytes(data)
            path.chmod(0o750)
            with patch("sys.argv", ["edit_calls.py", "--rule-stdin", str(path)]), \
                    patch("sys.stdin", io.StringIO('{"old":"old","new":"updated"}')), \
                    patch("sys.stdout", new_callable=io.StringIO) as out, patch("sys.stderr"):
                edit_calls.main()
                self.assertIn("-old()\n+updated()", out.getvalue())
            self.assertEqual(path.read_bytes(), data)
            with patch("sys.argv", ["edit_calls.py", "--rule-stdin", "--apply", str(path)]), \
                    patch("sys.stderr"), self.assertRaises(SystemExit):
                edit_calls.main()
            self.assertEqual(edit_calls.migrate(path, "old", "updated", True), 1)
            self.assertEqual(path.read_bytes(), data.replace(b"old", b"updated"))
            self.assertEqual(path.stat().st_mode & 0o777, 0o750)
            self.assertEqual(edit_calls.migrate(path, "old", "updated", True), 0)

    def test_invalid_source_and_links(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "example.py"
            path.write_text("old(\n")
            with self.assertRaises(SyntaxError):
                edit_calls.migrate(path, "old", "updated", True)
            self.assertEqual(path.read_text(), "old(\n")
            link = path.with_name("link.py")
            link.symlink_to(path)
            with self.assertRaises(ValueError):
                edit_calls.migrate(link, "old", "updated", True)

    def test_preserves_concurrent_edit(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "example.py"
            path.write_text("old()")
            def concurrent(source: str, old: str, new: str) -> tuple[str, int]:
                path.write_text("other()")
                return "updated()", 1

            with patch("edit_calls.transform", concurrent), self.assertRaises(ValueError):
                edit_calls.migrate(path, "old", "updated", True)
            self.assertEqual(path.read_text(), "other()")
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_fixture(self) -> None:
        self.assertEqual(edit_calls.benchmark()["changed_calls"], 1000)
