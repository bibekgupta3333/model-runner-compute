import unittest

from check_config import validate


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.service = {
            "cpus": 12,
            "mem_limit": "200000000000",
            "environment": {"OLLAMA_CONTEXT_LENGTH": "1024", "RUNNER_MODEL": "test"},
            "ports": [{"host_ip": "127.0.0.1"}],
        }

    def test_upper_bounds(self):
        validate(self.service)

    def test_invalid_limits_and_public_binding(self):
        for override in (
            {"cpus": 13},
            {"cpus": 0},
            {"mem_limit": "200000000001"},
            {"mem_limit": "0"},
            {"ports": [{"host_ip": "0.0.0.0"}]},
        ):
            with self.subTest(override=override), self.assertRaises(ValueError):
                validate(self.service | override)
