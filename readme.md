# Model Runner Compute

For dedicated TPU inference, [deploy the TPU gateway from your Mac](docs/gcp-tpu.md).
Cloud Run forwards authenticated requests to a persistent vLLM worker.
Start it manually or schedule daily service. See [shutdown and resource removal](docs/gcp-tpu-cleanup.md).

For a CPU-only chat API, run Docker. Use Ollama on a laptop or
Linux VM, [SGLang on Intel Xeon](docs/sglang.md) for a Hugging Face
checkpoint, or [Colibri](docs/colibri.md) for Qwen3-Coder 30B GGUF.
Check the model license before use.

Use [Terraform deployment](docs/deployment.md) to create a dedicated AWS,
GCP or Azure VM, select a model and measure inference cost. Start with
`make plan CLOUD=aws` after configuring your SSH key and source CIDR.

For external access on AWS, Google Cloud or Azure, configure the
[Nginx HTTPS gateway](docs/nginx.md) on port 8443. Runner ports stay private.

For OpenCode, use the [local optimizer](docs/optimizer.md) to trim tool
catalogs, route small requests to [MLX](docs/mlx.md), and replay eligible
responses. [Preview a Python call migration](docs/edit-calls.md) without
sending the source file to the model.

## Start on a laptop

For short, tool-free OpenCode questions on Apple Silicon, see
[the fast Mac runner](docs/fast-mac.md). Start it once with
`python3 scripts/fast_mac.py start`, then ask `./quick "Explain Python generators"`.

### Docker laptop profile

Install Docker Engine 28+ with Compose 2.30+ (Docker Desktop on macOS),
GNU Make and Python 3.10+. Start Docker. No pip packages are required.

```sh
make test
make up
make smoke
python3 client.py --prompt "What is a CPU?"
make down
```

The first start downloads the runtime and Qwen2.5 0.5B. Allow several GB
of disk space. The **1 GB limit applies to container RAM**. The model cache
survives `make down`. Leave the service running while using the
[REST API](docs/api.md) at `http://127.0.0.1:11434/v1`.

## Choose a deployment

| Profile | Container CPU quota | RAM limit | Context | Model |
|---|---:|---:|---:|---|
| [Laptop defaults](.env.example) | 2 | 1 GB | 1,024 | qwen2.5:0.5b |
| [VM example](.env.vm.example) | 10 | 48 GB | 65,536 | qwen3-coder:30b |

Copy the desired example to `.env` if you have no local configuration.
Edit it to fit the host, then rerun `make up` and `make smoke`. Shell variables
override the file. These profiles and Make targets use Ollama.

- [System requirements and operations](docs/system.md)
- [Architecture and trust boundaries](docs/architecture.md)
- [Google Compute Engine, AWS EC2 and Azure VMs](docs/vm.md)
- [OpenCode setup](docs/opencode.md)
- [Authenticated HTTPS gateway](docs/https.md)
- [Investigation and work breakdown](docs/plan.md)
- [Contributor guide](AGENTS.md) and [changelog](CHANGELOG.md)
