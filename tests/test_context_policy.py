import copy
import unittest

from context_policy import reduce_request


def tool(name: str, description: str = "") -> dict:
    return {"type": "function", "function": {"name": name, "description": description,
                                            "parameters": {"type": "object"}}}


class ContextPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.core = ["bash", "read", "write", "edit", "apply_patch", "grep", "glob"]
        self.body = {
            "stream": True,
            "messages": [{"role": "user", "content": "Fix a typo"}],
            "tools": [tool(name) for name in self.core] + [
                tool("mcp__github__listIssues"), tool("mcp__github__addComment"),
                tool("calendar_book"), tool("remote_post", "Send a Slack notification"),
            ],
        }

    def test_stable_subset_and_no_mutation(self) -> None:
        original = copy.deepcopy(self.body)
        reduced = reduce_request(self.body)
        self.assertEqual(reduced["tools"], self.body["tools"][:7])
        self.assertEqual(reduced["messages"], self.body["messages"])
        self.assertTrue(reduced["stream"])
        self.assertEqual(self.body, original)
        self.assertEqual(reduce_request(reduced), reduced)

    def test_instructions_calls_and_tool_results_are_preserved(self) -> None:
        messages = [
            {"role": "developer", "content": "Always use calendar_book."},
            {"role": "assistant", "tool_calls": [
                {"id": "a", "type": "function", "function": {"name": "remote_post", "arguments": "{}"}},
            ]},
            {"role": "tool", "tool_call_id": "a", "content": "mcp__github__addComment"},
            {"role": "user", "content": [{"type": "text", "text": "browse issues"},
                                         {"type": "image_url", "image_url": {"url": "test"}}]},
        ]
        self.body["messages"] = messages
        result = reduce_request(self.body)
        self.assertEqual(result["messages"], messages)
        self.assertEqual(result["tools"], self.body["tools"][:8] + self.body["tools"][9:])

    def test_direct_mentions_not_limited_by_ranking(self) -> None:
        names = [f"mcp__demo__action_{i}" for i in range(10)]
        self.body["tools"].extend(tool(n) for n in names)
        self.body["messages"][0]["content"] = " ".join(names) + " send Slack notification"
        result = reduce_request(self.body)
        self.assertEqual(result["tools"], self.body["tools"][:7] + self.body["tools"][10:])

    def test_bounded_matches_and_stable_order(self) -> None:
        self.body["tools"].extend(tool(f"mcp__mail__test_{i}") for i in range(100))
        self.body["messages"][0]["content"] = "mail"
        result = reduce_request(self.body)
        self.assertEqual(result["tools"], self.body["tools"][:7] + self.body["tools"][-100:-96])

    def test_preserves_constrained_or_unknown_requests(self) -> None:
        for extra in (
            {"tools": self.body["tools"][:3]},
            {"tools": self.body["tools"] + [{"type": "custom"}]},
            {"tools": self.body["tools"] * 2},
            {"messages": [{"role": "user", "content": []}]},
            {"tool_choice": "required"},
            {"tool_choice": {"type": "function", "function": {"name": "calendar_book"}}},
            {"messages": [{"role": "user", "content": "hi", "tool_calls": [None]}]},
        ):
            body = {**self.body, **extra}
            self.assertEqual(reduce_request(body), body)
