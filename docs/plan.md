# Inference runner plan and work breakdown structure

## Investigation

The repository starts with a README and no application dependencies. The
first milestone is a single-host chat API that runs on CPU within
12 vCPUs and 200 GB of RAM. Use the [official Ollama image](https://docs.ollama.com/docker)
for model management and its [OpenAI-compatible endpoint](https://docs.ollama.com/api/openai-compatibility)
to avoid maintaining a second HTTP server. Start with
[Qwen2.5 0.5B](https://ollama.com/library/qwen2.5:0.5b), an Apache 2.0
model with a 398 MB download. Its small size suits integration testing.
Evaluate quality separately for each workload.

A raw Transformers checkpoint or a different task such as speech recognition
may need a dedicated runtime. Defer multi-host scheduling and public access
until traffic, hardware, authentication and cost requirements are known.

## Work breakdown

Items 1–10 are complete for the laptop release. Cloud validation remains open.

| ID | Depends on | Work and acceptance check |
|---|---|---|
| 1 | — | Check runtime support for CPU and chat completions. |
| 2 | — | Identify a supported VM deployment path and private access method. |
| 3 | — | Verify a small model tag, size and license. |
| 4 | 1–3 | Document VM installation, access, verification and shutdown. |
| 5 | 1, 3 | Build a client that fails on HTTP errors or empty completions. |
| 6 | 1, 3 | Add offline tests for the client contract. |
| 7 | 1–3 | Configure Compose, persistent storage, model selection and CPU/RAM limits. Validate both configurations. |
| 8 | 5–7 | Review startup, network exposure and failure handling. |
| 9 | 4, 7 | Review VM instructions against the actual commands. |
| 10 | 5–7 | Check test coverage and run a live completion and restart test. |

Before a cloud rollout, repeat the smoke test on the selected VM and measure latency, peak memory and cost with
representative prompts. Cloud deployment requires a project, zone and budget.
