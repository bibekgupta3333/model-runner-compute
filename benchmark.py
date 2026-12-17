"""Measure streamed chat latency and end-to-end throughput on loopback."""

import argparse
import json
import os
import time
from http.client import HTTPConnection
from typing import Iterable


def measure(lines: Iterable[bytes], started: float) -> dict:
    first = None
    tokens = None
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            break
        event = json.loads(data)
        if event.get("error"):
            raise ValueError(event["error"])
        if event.get("usage"):
            tokens = event["usage"].get("completion_tokens")
        for choice in event.get("choices", []):
            if first is None and choice.get("delta", {}).get("content"):
                first = time.perf_counter()
    else:
        raise ValueError("stream ended before [DONE]")
    if first is None:
        raise ValueError("no text received")
    elapsed = time.perf_counter() - started
    return {"first_text_s": round(first - started, 3), "elapsed_s": round(elapsed, 3),
            "output_tokens": tokens, "tokens_per_s": round(tokens / elapsed, 2) if tokens else None}


def run(port: int, model: str) -> dict:
    payload = {
        "model": model, "temperature": 0, "max_tokens": 64, "stream": True,
        "stream_options": {"include_usage": True},
        "messages": [{"role": "user", "content": "Write a Python binary search function with a docstring and two tests."}],
    }
    conn = HTTPConnection("127.0.0.1", port, timeout=180)
    try:
        started = time.perf_counter()
        headers = {"Content-Type": "application/json"}
        if port == 8000 and os.getenv("COLI_API_KEY"):
            headers["Authorization"] = "Bearer " + os.environ["COLI_API_KEY"]
        conn.request("POST", "/v1/chat/completions", json.dumps(payload), headers)
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}: {response.read(300)!r}")
        return measure(response, started)
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    for sample in range(3):
        print(json.dumps({"model": args.model, "sample": sample + 1,
                          **run(args.port, args.model)}), flush=True)
