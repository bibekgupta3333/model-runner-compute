# Connect OpenCode to the CPU VM

For short, tool-free replies on the same AWS instance, use
[`opencode --agent runner-ec2-fast`](ec2-fast.md).

For a local, tool-free draft while the VM is busy, see
[the Mac CPU quick launcher](fast-mac.md). It uses a smaller model.

For a workspace profile that includes automatic tool selection and
response caching, see the [local optimizer](optimizer.md). The following
instructions also support connecting directly to the VM.

For [Colibri](colibri.md), use an OpenAI-compatible chat provider at
`http://127.0.0.1:8000/v1` with model ID `qwen3-coder-30b` and the
Colibri bearer key. Set the context budget to 8,192 tokens for standalone
Compose or 262,144 for the AWS r8i.2xlarge release. For the public gateway
use `https://IP:8443/v1` and its client token. Allow 8,192 output tokens
within the AWS context window. Start a fresh session after changing limits.

For a large tool catalog, use a dedicated agent with a small tool set.
On workstations with the `colibri` agent configured, start it with
`opencode --agent colibri`. Selecting the model alone keeps the current
agent's tool definitions. Keep the tool list and initial instructions
stable across turns to benefit from cached prefixes.

## Quick questions without tools

When the question includes the relevant code, the optional
[`colibri-quick` agent](../scripts/opencode-quick.json) skips tool definitions.
It cannot inspect or edit files, run commands or call MCP servers. Project
instructions and conversation history still count toward the prompt.

From the repository root with an existing `aws-colibri` provider, run
the following command. Replace the model ID if your provider has a
different name. This example uses OpenCode 1.19.6.

```sh
OPENCODE_CONFIG="$PWD/scripts/opencode-quick.json" \
  opencode run --agent colibri-quick -m aws-colibri/qwen3-coder-30b \
  --title "Quick question" 'Explain why Python evaluates 0.1 + 0.2 != 0.3.'
```

The override applies only to that command. Omit `run`, the title and the
question to start interactive chat. Use your usual coding agent for
repository work. Smaller prompts reduce input processing time without
changing the model's output speed.

## Ollama

The Ollama discovery instructions below apply only to port 11434.

### Prepare the VM

[Ollama’s OpenCode guide](https://docs.ollama.com/integrations/opencode)
calls for at least 64K tokens of context. The laptop smoke test uses a
smaller window. For the VM, start with [Qwen3 Coder 30B](https://ollama.com/library/qwen3-coder:30b)
and allow about 19 GB for weights plus space for Docker and runtime data.
On a 12 vCPU VM with at least 64 GB RAM, copy the settings from
[the VM example](../.env.vm.example). Set these values in the VM repository’s `.env` and run `make up`.

```dotenv
MODEL=qwen3-coder:30b
CONTEXT_LENGTH=65536
PORT=11434
CPUS=10
MEMORY_BYTES=48000000000
```

Large prompts can take substantial time on CPU. Start with a small task.
After a request, run `docker compose exec ollama ollama ps` on the VM to
check the loaded model, processor and context size.

### Connect from your laptop

Stop any laptop runner using port 11434 with `make down`. Open the
[SSH tunnel](vm.md#connect-from-your-workstation) and leave it running.
Verify that the remote model appears in both inventories.

```sh
curl -fsS http://127.0.0.1:11434/api/tags
curl -fsS http://127.0.0.1:11434/v1/models
```

[OpenCode’s built-in Ollama provider](https://opencode.ai/docs/providers/#ollama)
discovers local models automatically. Run `opencode` from your project,
open `/models`, select `ollama/qwen3-coder:30b` and ask for a short explanation
of a function. Review proposed commands before approving them.

To specify the endpoint explicitly, merge this into the project’s
`opencode.jsonc` on versions with the built-in `providers` schema.

```json
{
  "$schema": "https://opencode.ai/config.json",
  "providers": {
    "ollama": {
      "settings": { "baseURL": "http://127.0.0.1:11434/v1" }
    }
  }
}
```

Older releases using singular `provider` should follow the
[manual configuration](https://docs.ollama.com/integrations/opencode#manual-setup)
with the same model tag and URL. For remote access without an SSH tunnel, use
the [authenticated HTTPS gateway](https.md). Keep the tunnel private. Ollama
accepts unauthenticated requests, and OpenCode may send repository content to
the VM.
A future REST proxy must forward native discovery requests to `/api/tags`
and `/api/show` alongside streaming `/v1/chat/completions` for this setup.
