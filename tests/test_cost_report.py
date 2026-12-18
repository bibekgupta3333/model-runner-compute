import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from cost_report import compare, report


class CostReportTests(unittest.TestCase):
    @patch("benchmark.run")
    def test_warm_cost_and_comparison(self, run) -> None:
        samples = [{"output_tokens": 10, "elapsed_s": seconds} for seconds in (60, 1, 3)]
        run.side_effect = samples
        record = report("aws", "us-east-2", 11434, "example", 0.18)
        self.assertEqual(run.call_args_list, [call(11434, "example")] * 3)
        self.assertEqual(record["samples"], samples)
        self.assertEqual(record["warm_tokens_per_s"], 5)
        self.assertEqual(record["usd_per_million_tokens"], 10)
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as output:
            path = Path(directory) / "reports.jsonl"
            other = dict(record, cloud="gcp", region="us-central1")
            path.write_text(json.dumps(record) + "\n" + json.dumps(other))
            compare(path)
            self.assertIn("us-east-2", output.getvalue())
            self.assertIn("us-central1", output.getvalue())

    @patch("benchmark.run")
    def test_unknown_price_or_usage(self, run) -> None:
        run.return_value = {"output_tokens": 10, "elapsed_s": 2}
        record = report("azure", "eastus", 8000, "example", None)
        self.assertEqual(record["warm_tokens_per_s"], 5)
        self.assertIsNone(record["usd_per_million_tokens"])
        run.return_value = {"output_tokens": None, "elapsed_s": 2}
        record = report("azure", "eastus", 8000, "example", 0.2)
        self.assertIsNone(record["warm_tokens_per_s"])
        self.assertIsNone(record["usd_per_million_tokens"])

    def test_invalid_price(self) -> None:
        for price in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                report("aws", "us-east-2", 8000, "example", price)
