"""Measure streamed chat latency and end-to-end throughput on loopback."""

import argparse
import json
import os
import time
from http.client import HTTPConnection
from typing import Iterable

DEFAULT_PROMPT = "Write a Python binary search function with a docstring and two tests."


def measure(lines: Iterable[bytes], started: float) -> dict:
    first = None
    tokens = prompt_tokens = None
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
            prompt_tokens = event["usage"].get("prompt_tokens")
        for choice in event.get("choices", []):
            if first is None and choice.get("delta", {}).get("content"):
                first = time.perf_counter()
    else:
        raise ValueError("stream ended before [DONE]")
    if first is None:
        raise ValueError("no text received")
    finished = time.perf_counter()
    elapsed = finished - started
    decode_s = finished - first
    # Approximate the first content event as one token. SSE may batch tokens.
    decode_rate = (tokens - 1) / decode_s if tokens and tokens > 1 and decode_s > 0 else None
    return {"first_text_s": round(first - started, 3), "elapsed_s": round(elapsed, 3),
            "prompt_tokens": prompt_tokens,
            "decode_tokens_per_s": round(decode_rate, 2) if decode_rate else None,
            "output_tokens": tokens, "tokens_per_s": round(tokens / elapsed, 2) if tokens else None}


def run(port: int, model: str, *, prompt: str = DEFAULT_PROMPT,
        max_tokens: int = 64) -> dict:
    payload = {
        "model": model, "temperature": 0, "max_tokens": max_tokens, "stream": True,
        "stream_options": {"include_usage": True},
        "messages": [{"role": "user", "content": prompt}],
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


def alternating_prompts() -> list[str]:
    short = "Write a Python function to merge two sorted lists. Include a docstring and tests."
    records = "".join(f"item_{i:05d} = {i * 7:05d}\n" for i in range(36))
    long = f"Read the data, then write code to parse it.\n{records}\nWrite a Python parser with tests."
    return [short, short, long, short, long, short]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--alternating", action="store_true",
                        help="Measure prompt reuse after an intervening coding request")
    args = parser.parse_args()
    prompts = alternating_prompts() if args.alternating else [DEFAULT_PROMPT] * 3
    for sample, prompt in enumerate(prompts, start=1):
        print(json.dumps({"model": args.model, "sample": sample,
                          **run(args.port, args.model, prompt=prompt,
                                max_tokens=96 if args.alternating else 64)}), flush=True)
