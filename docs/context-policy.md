# OpenCode tool selection

The optimization proxy reduces large OpenAI chat tool catalogs before inference.
It leaves every message, tool result and retained schema intact. It never
creates new permissions or runs a tool.

For automatic selection with more than eight function definitions, the proxy keeps

- Core coding tools (`bash`, `read`, `write`, `edit`, `apply_patch`, `glob`, `grep`).
- Functions named explicitly in user, system or developer text, plus functions
  called earlier in the conversation.
- Up to four additional matches for the latest user text. Names and MCP
  namespaces carry more weight than description words. Selected tools retain
  the caller's order.

For example, mention `mcp__github__listIssues` by its exact exported name
to keep it available. A general request such as "find issues" may match
several services. Ranking is lexical and can miss a useful tool.

Send the request header `X-Runner-Tools: all` to disable filtering for
discovery, debugging or workflows that depend on the entire catalog.
Explicit tool choices, mixed tool types, small catalogs and requests without
a usable text query or selection already pass through unchanged.

Reducing definitions can speed up the first response. Long message histories
still count toward the model context, and changing tools can reduce prefix
cache hits. Use a stable, small agent for repetitive work.

Run `python3 -m unittest discover -s tests -p test_context_policy.py`
to check the policy offline.
