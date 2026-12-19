# Changelog

## Unreleased

- Set TPU serving hours to 8 AM until 2 AM the next day in New York.
  The scheduler retires active and queued workers at closing.

- Added a [Mac-deployed Google Cloud TPU gateway](docs/gcp-tpu.md)
  with model profiles, authenticated FastAPI streaming, automatic worker
  startup, idle shutdown and [cleanup instructions](docs/gcp-tpu-cleanup.md).

- Recorded [four-chip TPU v5e measurements](docs/benchmarks/tpu-v5e-4.md)
  for Qwen3-Coder 30B FP8, including first-content delays and decode speed.

- Added an optional Qwen2.5-Coder 0.5B EC2 service, authenticated
  `/fast/v1` route and `runner-ec2-fast` OpenCode agent alongside Colibri.

- Separated OpenCode skill instructions from Runner-Fast questions and
  added a five-turn local benchmark for repeated greetings and topic changes.

- Added an optional authenticated Mac CPU runner, `runner-fast` OpenCode
  agent, `./quick` launcher and fresh-prompt latency benchmark.

- Added an authenticated loopback optimizer, optional macOS login service
  and reversible OpenCode project settings. Added tool selection, local MLX
  routing, exact response replay and opt-in prefix preloading.
- Added validated Python call migration previews and explicit local edits.
- Added repeatable stream replay benchmarks and an isolated AWS comparison
  of Colibri prompt lookup decoding.

- Enabled smaller prefix blocks and shorter cached turns on AWS Colibri.
  Added `benchmark.py --alternating` and separate decode throughput estimates.

- Added an optional `colibri-quick` OpenCode profile for questions that
  need no tools or repository access.

- Increased the AWS Colibri prefix cache budget to 10 GiB for long OpenCode
  sessions that share prompt prefixes across requests.

- Enabled the full 262,144-token Qwen context, all eight vCPUs and uncapped
  container memory for Colibri releases on AWS r8i.2xlarge.

- Added optional AWS HTTP-01 validation and a Certbot renewal hook for
  publicly trusted HTTPS on the inference gateway's Elastic IP.

- Added opt-in public IPv4 access for the AWS HTTPS gateway. SSH remains
  limited to the configured workstation.

- Set Google Compute Engine to the 12-vCPU, 250 GiB extended-memory N4
  profile with a 500 GiB Hyperdisk Balanced and added mocked plan tests.

- Restricted AWS provisioning and releases to r8i.2xlarge with 8 vCPUs
  and 64 GiB RAM, including Spot deployments.

- Added Terraform for AWS, Google Cloud and Azure, SSH releases, model-based
  engine selection, GitHub Actions validation and manual deployment.
- Added host status, optional idle shutdown and comparable JSONL benchmarks
  with optional compute cost estimates.

- Added an optional authenticated Nginx HTTPS gateway on port 8443 for
  Colibri, Ollama and SGLang, with restricted routes and streaming support.

- Fixed the ARM64 Colibri build on Apple Silicon and added a 1 GB
  Qwen3.5-0.8B local smoke test profile.

- Added authenticated Colibri serving with a read-only Qwen3-Coder GGUF
  mount and a streaming benchmark for all three services.

- Added a separate Xeon CPU deployment for SGLang with a configurable
  Hugging Face model, persistent cache and private chat endpoint on port 30000.

- Added a CPU-only Docker Compose inference service with cached models,
  loopback access and resource validation.
- Added M4 Pro smoke-test defaults and an example Linux VM profile.
- Added a Python chat client, offline tests and live inference checks.
- Documented the architecture, REST API, OpenCode setup and VM operations
  for Google Compute Engine, AWS EC2 and Azure.
- Added an authenticated Caddy HTTPS gateway example that keeps Ollama on
  loopback and exposes only inference and discovery routes.
- Documented redirecting port 80 to the HTTPS gateway.
