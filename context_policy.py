"""Select existing OpenAI function definitions without rewriting the conversation."""

import re

_CORE = {"bash", "read", "write", "edit", "apply_patch", "glob", "grep"}
_GENERIC = set("mcp tool tools please help using this that with from into about what when "
               "which show find list search read write create update delete fetch".split())


def _terms(text: str) -> set[str]:
    # Split both MCP namespaces and camelCase action names.
    words = re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower())
    return {word.removesuffix("s") for word in words if len(word) > 2 and word not in _GENERIC}


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(part["text"] for part in content if isinstance(part, dict)
                        and part.get("type") in ("text", "input_text")
                        and isinstance(part.get("text"), str))
    return ""


def reduce_request(body: dict) -> dict:
    """Keep core, named and previously used functions plus up to four relevant tools."""
    tools = body.get("tools")
    messages = body.get("messages")
    if not isinstance(tools, list) or len(tools) <= 8 or not isinstance(messages, list):
        return body
    if body.get("tool_choice", "auto") != "auto" or "functions" in body:
        return body

    functions = {}
    for tool in tools:
        if not isinstance(tool, dict) or tool.get("type") != "function":
            return body
        function = tool.get("function")
        if not isinstance(function, dict) or not isinstance(function.get("name"), str):
            return body
        name = function["name"]
        if not name or name in functions:
            return body
        functions[name] = function

    keep = set(_CORE)
    mentions = set()
    query = ""
    for message in messages:
        if not isinstance(message, dict):
            return body
        if message.get("role") in ("system", "developer", "user"):
            text = _text(message.get("content"))
            mentions.update(re.findall(r"[a-z0-9_-]+", text.lower()))
            if message["role"] == "user" and text.strip():
                query = text
        calls = message.get("tool_calls") or []
        if not isinstance(calls, list) or "function_call" in message:
            return body
        for call in calls:
            function = call.get("function") if isinstance(call, dict) else None
            if not isinstance(function, dict) or not isinstance(function.get("name"), str):
                return body
            keep.add(function["name"])
    if not query:
        return body

    terms = _terms(query)
    scores = {}
    for name, function in functions.items():
        if name.lower() in mentions:
            keep.add(name)
        if name in keep:
            continue
        description = function.get("description", "")
        if not isinstance(description, str):
            return body
        # A tool name match outweighs incidental words from long MCP descriptions.
        score = 4 * len(_terms(name) & terms) + min(3, len(_terms(description[:384]) & terms))
        if score:
            scores[name] = score
    keep.update(sorted(scores, key=scores.get, reverse=True)[:4])
    selected = [tool for tool in tools if tool["function"]["name"] in keep]
    if not selected or len(selected) == len(tools):
        return body
    return {**body, "tools": selected}
