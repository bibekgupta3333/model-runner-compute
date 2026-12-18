import unittest
from unittest.mock import patch

from benchmark import alternating_prompts, measure


class StreamTests(unittest.TestCase):
    def test_alternating_prompts_repeat_after_interruption(self) -> None:
        prompts = alternating_prompts()
        self.assertEqual(prompts[2], prompts[4])
        self.assertNotEqual(prompts[2], prompts[3])
        self.assertGreater(len(prompts[2]), len(prompts[3]))

    @patch("benchmark.time.perf_counter", side_effect=[11, 14])
    def test_reports_first_text_and_usage(self, clock) -> None:
        result = measure([
            b'data: {"choices":[{"delta":{"role":"assistant"}}]}',
            b'data: {"choices":[{"delta":{"content":"Example"}}]}',
            b'data: {"choices":[],"usage":{"completion_tokens":8,"prompt_tokens":32}}',
            b'data: [DONE]',
        ], 10)
        self.assertEqual(result["first_text_s"], 1)
        self.assertEqual(result["elapsed_s"], 4)
        self.assertEqual(result["tokens_per_s"], 2)
        self.assertEqual(result["prompt_tokens"], 32)
        self.assertEqual(result["decode_tokens_per_s"], 2.33)

    def test_no_decode_interval(self) -> None:
        for usage in (b'{}', b'{"completion_tokens":1}'):
            result = measure([
                b'data: {"choices":[{"delta":{"content":"OK"}}],"usage":' + usage + b'}',
                b'data: [DONE]',
            ], 0)
            self.assertIsNone(result["decode_tokens_per_s"])

    def test_stream_failures(self) -> None:
        for lines in ([], [b'data: [DONE]'], [b'data: {"error":"busy"}']):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                measure(lines, 0)
