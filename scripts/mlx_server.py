"""Single-model loopback chat adapter. Only scripts/mlx.sh supplies the model path."""

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

MODEL = "mlx-community/Qwen2.5-Coder-0.5B-Instruct-4bit"


class Chat(BaseHTTPRequestHandler):
    timeout = 30

    def reply(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path != "/v1/models":
            self.send_error(404)
            return
        self.reply({"object": "list", "data": [{"object": "model", "id": MODEL}]})

    def event(self, data: dict) -> None:
        self.wfile.write(b"data: " + json.dumps(data).encode() + b"\n\n")

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 32768 or self.headers.get("Transfer-Encoding"):
                raise ValueError
            req = json.loads(self.rfile.read(size))
            prompt, limit, temperature = validate(req)
            tokens = tokenizer.apply_chat_template(
                prompt, tokenize=True, add_generation_prompt=True
            )
            if len(tokens) > 1536:
                raise ValueError
        except (ValueError, TypeError, KeyError, RecursionError):
            self.reply({"error": {"message": "Expected short text chat and 1-256 output tokens"}}, 400)
            return
        streaming = req.get("stream", False)
        meta = {"id": f"chatcmpl-{time.time_ns()}", "model": MODEL, "created": int(time.time())}
        text = []
        try:
            if streaming:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                meta["object"] = "chat.completion.chunk"
                self.event({**meta, "choices": [choice({"role": "assistant"})]})
            for part in stream_generate(
                model, tokenizer, tokens, max_tokens=limit, prefill_step_size=64,
                sampler=make_sampler(temp=temperature),
            ):
                if streaming and part.text:
                    self.event({**meta, "choices": [choice({"content": part.text})]})
                text.append(part.text)
            usage = {"prompt_tokens": len(tokens), "completion_tokens": part.generation_tokens,
                     "total_tokens": len(tokens) + part.generation_tokens}
            if streaming:
                self.event({**meta, "choices": [choice({}, part.finish_reason)]})
                if req.get("stream_options", {}).get("include_usage"):
                    self.event({**meta, "choices": [], "usage": usage})
                self.wfile.write(b"data: [DONE]\n\n")
            else:
                self.reply({**meta, "object": "chat.completion", "usage": usage, "choices": [
                    {"index": 0, "finish_reason": part.finish_reason,
                     "message": {"role": "assistant", "content": "".join(text)}}]})
        except (BrokenPipeError, ConnectionResetError):
            return


def choice(delta: dict, finish: str | None = None) -> dict:
    return {"index": 0, "delta": delta, "finish_reason": finish}


def validate(req: dict) -> tuple[list[dict], int, float]:
    if not isinstance(req, dict) or req.get("model") != MODEL or req.get("tools"):
        raise ValueError
    messages = req["messages"]
    if not isinstance(messages, list) or not messages:
        raise ValueError
    for m in messages:
        if (not isinstance(m, dict) or m.get("role") not in ("system", "user", "assistant")
                or not isinstance(m.get("content"), str) or m.get("tool_calls")):
            raise ValueError
    limit = req.get("max_tokens", req.get("max_completion_tokens", 128))
    temp = req.get("temperature", 0)
    if type(limit) is not int or not 1 <= limit <= 256:
        raise ValueError
    if type(temp) not in (int, float) or not 0 <= temp <= 2:
        raise ValueError
    if type(req.get("stream", False)) is not bool or not isinstance(req.get("stream_options", {}), dict):
        raise ValueError
    return messages, limit, float(temp)


if __name__ == "__main__":
    import mlx.core as mx

    # mlx-lm creates its generation stream during import.
    mx.set_default_device(mx.cpu)
    mx.set_cache_limit(32 * 1024**2)
    from mlx_lm import load, stream_generate
    from mlx_lm.sample_utils import make_sampler

    model, tokenizer = load(sys.argv[1])
    HTTPServer(("127.0.0.1", 8081), Chat).serve_forever()
