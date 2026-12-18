# Inference runner plan and work breakdown structure

## Investigation

The repository starts with a README and no application dependencies. The
first milestone is a single-host chat API using the
[provider-specific VM sizes](deployment.md). Use the [official Ollama image](https://docs.ollama.com/docker)
for model management and its [OpenAI-compatible endpoint](https://docs.ollama.com/api/openai-compatibility)
to avoid maintaining a second HTTP server. Start with
[Qwen2.5 0.5B](https://ollama.com/library/qwen2.5:0.5b), an Apache 2.0
model with a 398 MB download. Its small size suits integration testing.
Evaluate quality separately for each workload.

A raw Transformers checkpoint or a different task such as speech recognition
may need a dedicated runtime. Defer multi-host scheduling and public access
until traffic, hardware, authentication and cost requirements are known.

## Work breakdown

Items 1–10 are complete for the laptop release. See the
[cloud deployment results](deployment.md#validation) for the next milestone.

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

## Multi-cloud release work breakdown

The implementation uses Terraform for provider-specific resources and a
shared SSH bootstrap on Ubuntu 24.04 after cloud-init completes. Keeping
model downloads outside Terraform lets operators retry a failed deployment
without replacing the VM. Use a dedicated VM per deployment.

| Phase | Deliverable | Acceptance |
|---|---|---|
| P0.1 | Shared controller and bootstrap | Same commands on all clouds, secrets excluded from uploads |
| P0.2 | EC2 | Plan, launch isolated Spot VM, run inference, destroy and check inventory |
| P0.3 | Compute Engine | Format and validate Terraform, document project and zone constraints |
| P0.4 | Azure VM | Format and validate Terraform, document subscription and region constraints |
| P1.5 | Model registry | Resolve model to a compatible runner before provisioning |
| P1.6 | GitHub Actions | Test pull requests, manually release to an approved SSH host |
| P1.7 | Operations | Report health and memory, test optional idle shutdown without stopping active hosts |
| P2.8 | Measurement | Same streamed prompt on each host, report timing and compute cost per million tokens |

AWS on-demand quota was occupied during initial testing. Use a separate
Spot quota for disposable tests. A Spot interruption can terminate the VM.
Keep the existing inference server outside Terraform state.
