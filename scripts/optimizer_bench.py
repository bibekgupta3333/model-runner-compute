"""Measure successive streamed miss/hit pairs on the loopback optimizer."""

import argparse
import hashlib
import json
import math
import secrets
import sys
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import Iterator

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmark import measure
from optimizer import AUTO, CLOUD, LOCAL, STATE


def payload(model: str) -> bytes:
    # A new synthetic tag per pair avoids flushing the user's existing cache.
    prompt = f"Test {secrets.token_hex(6)}. Reply with only the numbers 1 through 10, separated by spaces."
    return json.dumps({
        "model": model, "messages": [{"role": "user", "content": prompt}],
        "temperature": 0, "stream": True, "max_tokens": 64,
        "stream_options": {"include_usage": True},
    }).encode()


def sample(port: int, token: str, data: bytes) -> tuple[dict, bytes]:
    conn = HTTPConnection("127.0.0.1", port, timeout=660)
    digest = hashlib.sha256()
    try:
        started = time.perf_counter()
        conn.request("POST", "/v1/chat/completions", data, {
            "Content-Type": "application/json", "Authorization": "Bearer " + token,
        })
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Optimizer HTTP {response.status}")
        if response.headers.get_content_type() != "text/event-stream":
            raise RuntimeError("Expected a streamed response")

        def lines() -> Iterator[bytes]:
            for line in response:
                digest.update(line)
                yield line

        stats = measure(lines(), started)
        # Wait for the proxy to commit the cache entry before starting the next request.
        digest.update(response.read())
        cache = response.getheader("X-Runner-Cache")
        if cache == "hit":
            stats["decode_tokens_per_s"] = None
            stats["tokens_per_s"] = None
        return dict(stats, cache=cache, route=response.getheader("X-Runner-Route")), digest.digest()
    finally:
        conn.close()


def pair(port: int, token: str, model: str) -> dict:
    data = payload(model)
    first, original = sample(port, token, data)
    second, replay = sample(port, token, data)
    verified = (first["cache"] == "miss" and second["cache"] == "hit"
                and first["route"] == second["route"] and original == replay)
    return {"model": model, "first": first, "second": second, "verified_hit": verified}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=(CLOUD, AUTO, LOCAL), default=CLOUD)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--pairs", type=int, default=1, help="Number of pairs, 0 runs until interrupted")
    parser.add_argument("--interval", type=float, default=60, help="Seconds to pause between pairs")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.pairs < 0 or not math.isfinite(args.interval) or args.interval <= 0:
        parser.error("Use a valid port, nonnegative pair count and positive interval")
    index = 0
    failed = False
    try:
        while not args.pairs or index < args.pairs:
            if index:
                time.sleep(args.interval)
            index += 1
            record = {"pair": index, "started_unix": time.time()}
            try:
                token = (STATE / "client.token").read_text().strip()
                record.update(pair(args.port, token, args.model))
            except (HTTPException, OSError, ValueError, RuntimeError, AttributeError, TypeError) as error:
                # Avoid logging upstream payloads, model answers or credentials.
                record.update(error=type(error).__name__, verified_hit=False)
            print(json.dumps(record), flush=True)
            failed |= not record["verified_hit"]
    except KeyboardInterrupt:
        return 130
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
