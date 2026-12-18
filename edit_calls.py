"""Preview or apply one literal Python call migration without executing source."""

import argparse
import ast
import difflib
import io
import json
import keyword
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
import tokenize


def validate(old: str, new: str) -> None:
    for name in (old, new):
        if not isinstance(name, str) or not all(
            part.isascii() and part.isidentifier() and not keyword.iskeyword(part)
            for part in name.split(".")
        ):
            raise ValueError("expected an ASCII identifier or dotted name")
    if old == new:
        raise ValueError("old and new must differ")


def parse_rule(text: str) -> tuple[str, str]:
    def unique(pairs: list[tuple]) -> dict:
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate rule key")
        return dict(pairs)

    rule = json.loads(text, object_pairs_hook=unique)
    if not isinstance(rule, dict) or set(rule) != {"old", "new"}:
        raise ValueError("rule must contain exactly old and new")
    validate(rule["old"], rule["new"])
    return rule["old"], rule["new"]


def transform(source: str, old: str, new: str) -> tuple[str, int]:
    """Replace exact call targets. AST columns are UTF-8 byte offsets."""
    validate(old, new)
    tree = ast.parse(source)
    raw = source.encode()
    starts = [0] + [m.end() for m in re.finditer(rb"\r\n?|\n", raw)]
    before, after = old.encode(), new.encode()
    target = ast.parse(new, mode="eval").body
    spans = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, (ast.Name, ast.Attribute)) or func.lineno != func.end_lineno:
            continue
        start = starts[func.lineno - 1] + func.col_offset
        end = starts[func.lineno - 1] + func.end_col_offset
        if raw[start:end] == before:
            spans.append((start, end))
            node.func = target

    if not spans:
        return source, 0
    result = bytearray()
    cursor = 0
    for start, end in sorted(spans):
        result.extend(raw[cursor:start])
        result.extend(after)
        cursor = end
    result.extend(raw[cursor:])
    updated = result.decode()
    parsed = ast.parse(updated)
    if ast.dump(tree) != ast.dump(parsed):
        raise ValueError("change affected syntax outside the intended call targets")
    compile(parsed, "<migration>", "exec")
    return updated, len(spans)


def benchmark() -> dict:
    def fixture(name: str) -> str:
        return "".join(
            f"def view_{i}(legacy, client, uid):\n"
            "    # legacy.fetch_user in comments must survive\n"
            '    label = "legacy.fetch_user"\n'
            f"    return label, {name}(uid)\n\n"
            for i in range(1000)
        )

    source, expected = fixture("legacy.fetch_user"), fixture("client.get_user")
    start = time.perf_counter()
    result, count = transform(source, "legacy.fetch_user", "client.get_user")
    if result != expected or count != 1000:
        raise ValueError("fixture validation failed")
    seconds = time.perf_counter() - start
    return {"changed_calls": count, "local_seconds": seconds, "calls_per_second": count / seconds}


def migrate(path: Path, old: str, new: str, apply: bool) -> int:
    info = path.lstat()
    if path.suffix != ".py" or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("expected a regular .py file without symbolic or hard links")
    data = path.read_bytes()
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    if encoding not in ("utf-8", "utf-8-sig"):
        raise ValueError("expected UTF-8 Python source")
    source = data.decode(encoding)
    updated, count = transform(source, old, new)
    if not count:
        return 0
    if not apply:
        for line in difflib.unified_diff(
            source.splitlines(True), updated.splitlines(True), str(path), str(path)
        ):
            sys.stdout.write(line if line.endswith("\n") else line + "\n")
        return count

    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        staged.write_bytes(updated.encode(encoding))
        staged.chmod(info.st_mode & 0o777)
        current = path.lstat()
        if (not os.path.samestat(info, current) or current.st_ctime_ns != info.st_ctime_ns
                or path.read_bytes() != data):
            raise ValueError("source changed during migration")
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("--old")
    parser.add_argument("--new")
    parser.add_argument("--rule-stdin", action="store_true", help="preview a JSON rule")
    parser.add_argument("--apply", action="store_true", help="write an explicit migration")
    parser.add_argument("--benchmark", action="store_true")
    args = parser.parse_args()
    try:
        if args.benchmark:
            if args.path or args.old or args.new or args.apply or args.rule_stdin:
                parser.error("--benchmark runs alone")
            print(json.dumps(benchmark()))
            return
        if not args.path:
            parser.error("provide a Python file")
        if args.rule_stdin:
            if args.apply or args.old or args.new:
                parser.error("stdin rules are preview only and cannot override explicit names")
            old, new = parse_rule(sys.stdin.read())
        elif args.old and args.new:
            old, new = args.old, args.new
        else:
            parser.error("provide --old and --new, or --rule-stdin")
        count = migrate(args.path, old, new, args.apply)
        print(f"{count} calls {'changed' if args.apply else 'matched'}", file=sys.stderr)
    except (OSError, SyntaxError, ValueError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
