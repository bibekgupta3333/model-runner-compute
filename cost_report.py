"""Measure warm inference throughput and compute cost, or compare JSONL runs."""

import argparse
import json
import math
from http.client import HTTPException
from pathlib import Path

import benchmark


def report(cloud: str, region: str, port: int, model: str, hourly_usd: float | None) -> dict:
    if hourly_usd is not None and (hourly_usd < 0 or not math.isfinite(hourly_usd)):
        raise ValueError("hourly USD must be finite and nonnegative")
    if not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")

    samples = [benchmark.run(port, model) for _ in range(3)]
    warm = samples[1:]
    rate = cost = None
    if all(s["output_tokens"] and s["elapsed_s"] > 0 for s in warm):
        rate = sum(s["output_tokens"] for s in warm) / sum(s["elapsed_s"] for s in warm)
        # Estimate continuous serial load, excluding storage, network and idle time.
        if hourly_usd is not None:
            cost = round(hourly_usd * 1_000_000 / (3600 * rate), 6)
    return {
        "cloud": cloud, "region": region, "model": model, "port": port,
        "hourly_usd": hourly_usd, "samples": samples,
        "warm_tokens_per_s": round(rate, 3) if rate else None,
        "usd_per_million_tokens": cost,
    }


def compare(path: Path) -> None:
    keys = ("cloud", "region", "port", "model", "hourly_usd", "warm_tokens_per_s",
            "usd_per_million_tokens")
    rows = [["Cloud", "Region", "Port", "Model", "USD/h", "Warm tok/s", "USD/M tokens"]]
    with path.open(encoding="utf-8") as records:
        for number, line in enumerate(records, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                rows.append([str(record[k]) if record[k] is not None else "-" for k in keys])
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError(f"invalid report at {path}:{number}: {exc}") from exc
    widths = [max(map(len, column)) for column in zip(*rows)]
    for row in rows:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="read a JSONL file without running inference")
    parser.add_argument("--cloud", choices=["aws", "gcp", "azure"])
    parser.add_argument("--region")
    parser.add_argument("--port", type=int)
    parser.add_argument("--model")
    parser.add_argument("--hourly-usd", type=float, help="VM compute price in USD per hour")
    args = parser.parse_args()
    try:
        if args.compare:
            compare(args.compare)
            return
        if not (args.cloud and args.region and args.port and args.model):
            parser.error("supply --cloud, --region, --port and --model or use --compare")
        result = report(args.cloud, args.region, args.port, args.model, args.hourly_usd)
        print(json.dumps(result, allow_nan=False))
    except (OSError, HTTPException, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Report failed: {exc}\n")


if __name__ == "__main__":
    main()
