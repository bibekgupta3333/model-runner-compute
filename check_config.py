"""Validate the resolved Docker Compose limits before starting inference."""

import json
import sys


def validate(service: dict) -> None:
    if not 0 < float(service["cpus"]) <= 12:
        raise ValueError("CPUS must be positive and at most 12")
    if not 0 < int(service["mem_limit"]) <= 200_000_000_000:
        raise ValueError("MEMORY_BYTES must be positive and at most 200000000000")
    env = service["environment"]
    if int(env["OLLAMA_CONTEXT_LENGTH"]) <= 0:
        raise ValueError("CONTEXT_LENGTH must be positive")
    if env["RUNNER_MODEL"].startswith("-") or not env["RUNNER_MODEL"].strip():
        raise ValueError("MODEL must be a model tag")
    ports = service["ports"]
    if len(ports) != 1 or ports[0].get("host_ip") != "127.0.0.1":
        raise ValueError("Publish only on 127.0.0.1")


if __name__ == "__main__":
    try:
        validate(json.load(sys.stdin)["services"]["ollama"])
    except (ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Invalid inference configuration: {exc}")
