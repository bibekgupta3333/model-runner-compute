"""Check simple Python examples without running generated code."""
import ast
import re

EXAMPLE = """Example task: Write a Python function called mirror that reverses a string. Include a test.
Example response:
```python
def mirror(s):
    return s[::-1]

assert mirror('abcd') == 'dcba'
```

Now answer this independent task:
"""


def needs_check(question: str) -> bool:
    lower = question.lower()
    return (bool(re.search(r"\b(write|create|implement|generate)\b", lower))
            and "python" in lower and "function" in lower
            and bool(re.search(r"\b(include|add|with)\s+(?:one |an? )?assert(?:ion)?s?\b", lower))
            and not re.search(r"\b(no|without|inside|within|omit|avoid|not)\b", lower))


def checked_code(answer: str, question: str) -> str | None:
    """Check for a definition and at least one separate assert exercising it."""
    block = re.search(r"```(?:python|py)?[ \t]*\n(.*?)```", answer, re.S | re.I)
    code = block.group(1) if block else answer
    try:
        tree = ast.parse(code)
        compile(tree, "<answer>", "exec")
    except (ValueError, SyntaxError, RecursionError):
        return None
    name = re.search(r"\bfunction (?:called|named) [`'\"]?([A-Za-z_]\w*)", question, re.I)
    definitions = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and (not name or node.name == name[1]):
            if not any(isinstance(s, ast.Assert) for s in ast.walk(node)):
                definitions.add(node.name)
        if isinstance(node, ast.Assert) and any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in definitions
            for n in ast.walk(node.test)
        ):
            return code.strip()
    return None
