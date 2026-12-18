"""Measure fresh OpenCode CLI calls and check simple answers without executing them."""
import argparse
import ast
import json
import re
from pathlib import Path
import secrets
import statistics
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def check(code: str, name: str) -> bool:
    """Recognize a direct sum of two arguments plus a separate passing literal test."""
    try:
        tree = ast.parse(code)
        compile(tree, "<benchmark>", "exec")
    except (ValueError, SyntaxError, RecursionError):
        return False
    if len(tree.body) != 2:
        return False
    fn, test = tree.body
    if not (isinstance(fn, ast.FunctionDef) and fn.name == name and not fn.decorator_list
            and len(fn.args.args) == 2 and len(fn.body) == 1 and isinstance(fn.body[0], ast.Return)
            and isinstance(test, ast.Assert) and isinstance(test.test, ast.Compare)):
        return False
    expr, comparison = fn.body[0].value, test.test
    if not (isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add)
            and isinstance(expr.left, ast.Name) and isinstance(expr.right, ast.Name)
            and {expr.left.id, expr.right.id} == {arg.arg for arg in fn.args.args}):
        return False
    call = comparison.left
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == name
            and len(call.args) == 2 and not call.keywords and len(comparison.ops) == 1
            and isinstance(comparison.ops[0], ast.Eq)):
        return False
    numbers = [*call.args, comparison.comparators[0]]
    return (all(isinstance(n, ast.Constant) and type(n.value) in (int, float) for n in numbers)
            and numbers[0].value + numbers[1].value == numbers[2].value)


def test_command_ok(answer: str) -> bool:
    """Allow naming the tests folder, but reject changing into it."""
    lower = answer.lower().replace("`", "")
    return ("make test" in lower
            and not re.search(r"(?:cd|navigate to|go to|from|change into) (?:the )?(?:\./)?tests\b", lower)
            and not any(term in lower for term in
                        ("make up", "start the service", "starts the service")))


def conversation() -> bool:
    """Replay follow-ups through the installed agent, including user plugins."""
    cmd = ["opencode", "run", "--agent", "runner-fast", "--model", "mac-cpu/qwen-fast",
           "--format", "json", "--title", "Runner-Fast conversation check"]
    project = ("make test", "make up", "quick_bench", "cpu inference")
    turns = [("hello", ("hello", "hi ", "hi!")),
             ("Hello what we can do here", project),
             ("what we can do here today ?", project),
             ("How can I run tests for this repository?", ("make test",)),
             ("What does HTTP 404 mean?", ("not found",))]
    session = None
    passed = True
    for index, (question, expected) in enumerate(turns, 1):
        start = time.monotonic()
        result = subprocess.run([*cmd, question], cwd=ROOT, stdin=subprocess.DEVNULL,
                                text=True, capture_output=True, timeout=60)
        events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        if result.returncode or not events or any(e.get("type") == "error" for e in events):
            raise SystemExit("OpenCode failed. Check the installed runner-fast profile.")
        if session is None:
            session = events[0]["sessionID"]
            cmd.extend(["--session", session])
        answer = "".join(e["part"]["text"] for e in events if e["type"] == "text")
        ok = (all(e.get("sessionID") == session for e in events)
              and any(term in answer.lower() for term in expected))
        if expected == ("make test",):
            ok &= test_command_ok(answer)
        passed &= ok
        print(json.dumps(dict(turn=index, elapsed_s=round(time.monotonic() - start, 3),
                              answer=answer, verified=ok)), flush=True)
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--conversation", action="store_true",
                        help="check five turns in one local OpenCode session")
    args = parser.parse_args()
    if args.conversation:
        raise SystemExit(0 if conversation() else 1)
    if args.runs < 1:
        parser.error("need at least one run")
    passed = []
    for i in range(args.runs):
        name = "add_" + secrets.token_hex(3)
        question = (f"Write a Python function called {name} that adds two numbers. "
                    "Include one assertion. Output only code.")
        start = time.monotonic()
        result = subprocess.run([str(ROOT / "quick"), question], cwd=ROOT, stdin=subprocess.DEVNULL,
                                text=True, capture_output=True)
        seconds = round(time.monotonic() - start, 3)
        ok = result.returncode == 0 and check(result.stdout, name)
        if ok:
            passed.append(seconds)
        print(json.dumps(dict(sample=i+1, elapsed_s=seconds, verified=ok)), flush=True)
    print(json.dumps(dict(verified=len(passed), attempted=args.runs,
                          verified_median_s=statistics.median(passed) if passed else None)))


if __name__ == "__main__":
    main()
