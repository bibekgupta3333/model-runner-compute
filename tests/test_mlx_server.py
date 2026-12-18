import unittest

from scripts.mlx_server import MODEL, validate


class LocalRequestTests(unittest.TestCase):
    def test_valid_text(self) -> None:
        messages = [{"role": "user", "content": "Hi"}]
        self.assertEqual(validate({"model": MODEL, "messages": messages}), (messages, 128, 0))

    def test_invalid_requests(self) -> None:
        base = {"model": MODEL, "messages": [{"role": "user", "content": "Hi"}]}
        for invalid in ({"model": "/tmp/other"}, {"messages": []}, {"max_tokens": 257},
                        {"temperature": float("nan")}, {"stream": 1}, {"tools": [{}]},
                        {"messages": [{"role": "user", "content": []}]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate({**base, **invalid})
