# Short OpenCode requests on Apple Silicon

Use `./quick` for small, self-contained questions. It runs a **smaller
0.5B model** on the Mac CPU, independently of the AWS inference queue.
It has no tools. Keep the AWS 30B coding agent for repository changes,
reasoning, long inputs and higher quality. Review generated code.

## Install and use

Requires Apple Silicon, Python 3.10+, OpenCode (tested on 2.6.4), curl
and macOS tar. Run from this repository.

```sh
python3 scripts/fast_mac.py start
./quick "Write a Python function called add_totals that adds two numbers. Include one assertion. Output only code."
python3 scripts/quick_bench.py --runs 10
python3 scripts/fast_mac.py status
```

The installer verifies SHA-256 digests for the
[llama.cpp b13465 release](https://github.com/ggml-org/llama.cpp/releases/tag/b13465)
and [Qwen2.5-Coder 0.5B Instruct Q4_0](https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/tree/ebb2015119c907b064c512bf053e945850b5875f).
It registers a per-user login agent and keeps about 460 MiB under
`~/Library/Application Support/local.model-runner.quick/`, including a
dedicated local key. The model stays loaded. It uses 6 generation threads,
8 prompt threads, an 8,192-token context, and no GPU offload. Sampled
resident memory was about 735 MiB. Native macOS has no Docker memory cap.

The endpoint binds to `127.0.0.1:8082` with API key authentication.
`./quick` starts a standalone OpenCode process with a temporary user
configuration, retains the global AGENTS.md and loads the project settings.
Unrelated user plugins and MCP servers stay out of this process. The
question is passed as a CLI argument and may appear in shell history
and OpenCode sessions. Avoid secrets. There is no automatic cloud retry.

For Python function requests that explicitly ask for an assertion, the
launcher supplies an unrelated formatting example, parses the result,
and checks for a separate assertion calling the function. It retries once
on a structural failure. No generated code is executed. This check does
not establish functional correctness. Use `--json` for OpenCode events.

## Optional integration with the optimizer

To register `runner-fast` in an existing optimizer installation, run the
following from this workspace. Restore checks for local config changes
before replacing the managed file. For a fresh install skip restore.

```sh
python3 scripts/optimizer-profile.py restore
python3 scripts/optimizer-profile.py install --fast
opencode --agent runner-fast
```

The existing default remains `runner-code`. Direct interactive OpenCode
uses your regular plugin environment and skips the launcher's Python
checks. `./quick --cloud "Your question"` uses the workspace's tool-free
AWS agent through the [optimizer](optimizer.md). It can wait behind other
requests and sends the question to your cloud instance.

## Measurement and removal

Run `python3 scripts/quick_bench.py --conversation` after installing the
profile to check five turns in one regular OpenCode session. Inspect the
printed answers as well as the keyword checks. The 0.5B model can repeat
suggestions and invent details.

The Mac server defaults to temperature zero when clients omit it.
The Mac chat template separates a recognized skills preamble from the
first question and adds short reminders for project questions. It keeps
the conversation history. To upgrade an existing runner, run
`python3 scripts/fast_mac.py stop`, then `python3 scripts/fast_mac.py start`,
reinstall the profile as above and open a new OpenCode session.

The benchmark generates a new function name for each prompt, disconnects
stdin and counts process startup and retries. It parses the returned
Python and checks for a direct sum and a matching literal assertion
without executing code. The check is intentionally narrow and can reject
valid alternatives. On an M4 Pro with the model resident, ten fresh
requests passed, with a 1.217 s median and a 0.785–2.502 s range.
Prefix reuse is possible. This is not a general coding quality score.
Earlier experiments with the small model missed assertions and sometimes
produced invalid code.

To remove the optional workspace agent, restore the profile and reinstall
without `--fast`. Run `python3 scripts/fast_mac.py stop` to unregister
the login service. Its files remain in Application Support for reuse.
