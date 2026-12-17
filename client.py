"""Request a single chat completion from the local inference server."""

import argparse
import json
import os
from http.client import HTTPException
from urllib.request import ProxyHandler, Request, build_opener


def complete(model: str, port: int, prompt: str) -> str:
    if not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "max_tokens": 128,
    }
    request = Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    if port == 8000 and os.getenv("COLI_API_KEY"):
        request.add_unredirected_header("Authorization", "Bearer " + os.environ["COLI_API_KEY"])
    with build_opener(ProxyHandler({})).open(request, timeout=120) as response:
        result = json.load(response)
    try:
        content = result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("malformed chat completion") from exc
    if not isinstance(content, str) or not content.strip():
        raise ValueError("expected a nonempty text completion")
    return content.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen2.5:0.5b")
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--prompt", default="Say hello.")
    args = parser.parse_args()
    try:
        print(complete(args.model, args.port, args.prompt))
    except (OSError, HTTPException, ValueError) as exc:
        parser.exit(1, f"Inference failed: {exc}\n")


if __name__ == "__main__":
    main()
