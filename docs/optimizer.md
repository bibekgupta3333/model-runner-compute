# Local OpenCode optimizer

The proxy listens on `127.0.0.1:8787`. It accepts authenticated
`GET /v1/models` and `POST /v1/chat/completions` with JSON and SSE.
It runs on the workstation. The public Nginx endpoint and live model
stay unchanged. This is a single-user service.

## Start

Use Python 3.10+ from the repository root. Provide the verified gateway
token in `nginx/private/client.token` and an HTTPS origin with a publicly
trusted certificate. Substitute the VM address in the commands below.

```sh
python3 optimizer.py --cloud https://HOST:8443
```

Add `--mlx` to enable [the optional local model](mlx.md) after starting
`sh scripts/mlx.sh serve` separately. Use Ctrl-C to stop a foreground run.

For a macOS login service, use these commands instead of the foreground
command. Start again to refresh code, credentials or flags.

```sh
python3 scripts/optimizer-mac.py start --cloud https://HOST:8443 --mlx
python3 scripts/optimizer-mac.py status
```

The login agent runs a private copy in
`~/Library/Application Support/local.model-runner.optimizer.<workspace-hash>/`
because the workspace may be under Downloads. This includes the proxy,
tool policy, both tokens, SQLite files and a startup log. The local MLX
process is independent. Restart it after login if needed.

## OpenCode

For one session run
`OPENCODE_CONFIG="$PWD/scripts/opencode-optimizer.json" opencode`.
For workspace defaults first exclude the local settings file, then install
the profile. Use the one-session option for tracked or JSONC configurations.

```sh
printf '\n/opencode.json\n' >> .git/info/exclude
python3 scripts/optimizer-profile.py install
opencode
opencode run --agent runner-quick --title "Quick question" 'Explain a Python tuple.'
```

Start a new session. The default `runner-code` agent can read, search
and list files. Commands and edits require approval. `runner-quick` has
no tools. Both use AWS, since project context can exceed the small
model's input budget. The profile uses the OpenAI-compatible provider
and a file reference to the proxy token. It was exercised with OpenCode
2.6.4. Installation retains existing named providers and agents.

## Routing and privacy

Use the proxy's separate `.deployment/optimizer/client.token` for clients.

```sh
printf 'Authorization: Bearer %s\n' "$(cat .deployment/optimizer/client.token)" |
  curl -fsS -H @- -H 'Content-Type: application/json' \
    http://127.0.0.1:8787/v1/chat/completions \
    -d '{"model":"runner-auto","temperature":0,"max_tokens":40,"messages":[{"role":"user","content":"What is 6 times 7?"}]}'
```

| Requested model | Destination |
|---|---|
| `qwen3-coder-30b` | AWS, including tool calls |
| `runner-auto` | With MLX enabled, eligible single-message text goes to MLX. Other requests and refused local connections can go to AWS. |
| `runner-local` | MLX only, requires `--mlx`. No cloud fallback. |

Automatic local routing requires one user message up to 1,024 UTF-8
bytes and at most 256 output tokens. Supported options include temperature,
stream and stream_options. Use the local-only route for private requests.
The proxy does not forward caller credentials to either model. It attaches
the configured backend key only for the cloud. The MLX port trusts local
processes. Use the full AWS model for complex work. The gateway remains
limited to one active generation. Independent Mac and AWS jobs can overlap.

The proxy filters [large tool catalogs](context-policy.md) while preserving
messages. To send all definitions, set `X-Runner-Tools: all`. Use the
[local migration planner](edit-calls.md) to avoid uploading entire Python
files for mechanical edits. The planner sends a description and prints a
validated preview. Applying a change requires explicit names and `--apply`.

## Caches and preloading

- Responses report `X-Runner-Route` and `X-Runner-Cache`. Only temperature-zero
  plain-text requests without tools qualify for replay. Successful complete
  output up to 512 KiB, including SSE and original usage, is stored locally
  in SQLite under an authenticated digest. Tokens in a hit were previously
  generated. New requests with changed history or generation options miss.
- The default TTL is 600 seconds and the limit is 128 entries. Use
  `Cache-Control: no-store` to skip lookup, storage and prefix recording.
  Use `--ttl 0` for a foreground proxy without response caching. Responses
  can contain sensitive text and are stored in plaintext. Expiry stops reuse,
  and does not guarantee secure erasure. Clear caches after replacing model
  weights under the same ID.
- Colibri reuses matching KV blocks in **VM memory**. A VM restart clears
  them. To rebuild a likely prefix, opt into saving a template by sending
  `X-Runner-Remember: system` on a cloud request. Only leading system and
  developer strings plus filtered tool schemas are saved. These may contain
  sensitive information. The serialized template must be 512–32,768 bytes.
  No user messages or tool results are included. Up to eight recently
  observed templates survive a proxy restart.
- Before an anticipated session, run the following to load the most
  frequently observed template seen in the past day, with recency as a
  tie-breaker. This uses the AWS slot, requests one output token, and does
  not execute tool calls. A 404 means there is no eligible template.
  No automatic background inference is scheduled.

```sh
printf 'Authorization: Bearer %s\n' "$(cat .deployment/optimizer/client.token)" |
  curl -fsS -H @- -X POST http://127.0.0.1:8787/optimizer/prewarm
```

## Measure and roll back

Run `make test` for offline coverage and the [benchmark](optimizer-bench.md)
for live timing. For a controlled speculative decoding comparison, run
`bash scripts/spec-test.sh` from this checkout on an idle r8i.2xlarge
with the Colibri image, benchmark.py and qwen3-coder.gguf present.
The two isolated containers use the same 8K test window, eight threads
and a 26 GiB cap, one at a time. The live context stays at 262,144.
A short AWS trial recorded 20.19–22.19 tokens/s with lookup disabled
and 22.27–22.28 enabled on repeated binary-search prompts. This sample
is too small to establish a reliable speedup. The test containers were
removed and the production setting was retained.

To undo a workspace install, restore the previous settings before stopping
the service. The restore command refuses to overwrite subsequent edits.

```sh
python3 scripts/optimizer-profile.py restore
python3 scripts/optimizer-mac.py stop
```

Stop removes the launch registration and copied cloud credential. Cache
files remain in the runtime directory under `.deployment/optimizer/`
(or the workspace for a foreground run). With the service stopped, remove
`responses.sqlite` and `prefixes.sqlite` there to discard cached data.
