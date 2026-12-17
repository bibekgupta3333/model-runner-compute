import unittest
from unittest.mock import patch

from benchmark import measure


class StreamTests(unittest.TestCase):
    @patch("benchmark.time.perf_counter", side_effect=[11, 14])
    def test_reports_first_text_and_usage(self, clock) -> None:
        result = measure([
            b'data: {"choices":[{"delta":{"role":"assistant"}}]}',
            b'data: {"choices":[{"delta":{"content":"Example"}}]}',
            b'data: {"choices":[],"usage":{"completion_tokens":8}}',
            b'data: [DONE]',
        ], 10)
        self.assertEqual(result["first_text_s"], 1)
        self.assertEqual(result["elapsed_s"], 4)
        self.assertEqual(result["tokens_per_s"], 2)

    def test_stream_failures(self) -> None:
        for lines in ([], [b'data: [DONE]'], [b'data: {"error":"busy"}']):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                measure(lines, 0)
