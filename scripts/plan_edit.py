"""Preview a Python call migration from a short natural-language request."""

import argparse
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from edit_calls import migrate, parse_rule

TOKEN = ROOT / ".deployment/optimizer/client.token"
PORT = 8787


def plan(intent: str) -> tuple[str, str]:
    if not intent.strip() or len(intent) > 512:
        raise ValueError("describe the migration in 1 to 512 characters")
    token = TOKEN.read_text().strip()
    if not token:
        raise ValueError("missing optimizer token")
    body = {
        "model": "qwen3-coder-30b", "temperature": 0, "max_tokens": 96, "stream": False,
        "messages": [
            {"role": "system", "content": (
                'Return only compact JSON like {"old":"legacy.fetch","new":"client.get"}. '
                "Use the requested old and new Python callee names without arguments. "
                "If ambiguous return {}. No markdown."
            )},
            {"role": "user", "content": intent},
        ],
    }
    conn = HTTPConnection("127.0.0.1", PORT, timeout=180)
    try:
        conn.request("POST", "/v1/chat/completions", json.dumps(body), {
            "Content-Type": "application/json", "Authorization": "Bearer " + token,
        })
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"optimizer returned HTTP {response.status}")
        try:
            choice = json.loads(response.read(65536))["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise ValueError("expected a completed response")
            return parse_rule(choice["message"]["content"])
        except (TypeError, AttributeError, IndexError, KeyError, ValueError) as exc:
            raise ValueError("optimizer did not return a valid call migration") from exc
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("intent", help="short migration description sent to the model")
    args = parser.parse_args()
    try:
        old, new = plan(args.intent)
        count = migrate(args.path, old, new, apply=False)
        print(f"Preview only. {old} → {new} ({count} matched)", file=sys.stderr)
    except (OSError, HTTPException, SyntaxError, ValueError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
