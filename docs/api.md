# CPU inference REST API

Run `make up` locally or open the [VM tunnel](vm.md#connect-from-your-workstation).
Keep the endpoint private. [Local Ollama](https://docs.ollama.com/api/openai-compatibility)
ignores API keys. Set the address to match your local port.

## List installed models

```sh
base=http://127.0.0.1:11434
curl -fsS "$base/v1/models"
```

Use an exact `data[].id` from the response. The examples use the laptop
default. Listing a model does not verify that it fits in memory.

## Request one completion

```sh
curl -sS -i "$base/v1/chat/completions" \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen2.5:0.5b","messages":[{"role":"user","content":"Say hello."}],"max_tokens":32,"stream":false}'
```

Check for HTTP 200 and read `choices[0].message.content`. Include prior
messages in each request to continue a conversation.

## Stream server-sent events

```sh
curl -sS -N "$base/v1/chat/completions" \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen2.5:0.5b","messages":[{"role":"user","content":"Count to five."}],"max_tokens":32,"stream":true}'
```

Append each available `choices[0].delta.content` from the JSON `data:` events.
Stop at `data: [DONE]`. A proxy should forward events without buffering.

## Diagnose failures

- Connection refused usually means the service or SSH tunnel is down.
  Check the local port and run `docker compose ps` on the host.
- For a missing model, compare the tag with the inventory and rerun
  `make up` on the host with the desired `MODEL`.
- For timeouts or interrupted streams, inspect `docker compose logs --tail 50 ollama`.
  CPU model loading can delay the first token. If memory is exhausted,
  reduce context size or select a smaller model.
