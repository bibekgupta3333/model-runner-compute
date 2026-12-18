# Local MLX on Apple Silicon

Run from the repository root with macOS, `uv` and Python 3.12. Installation
uses an isolated virtual environment and a pinned public snapshot of
[Qwen2.5-Coder 0.5B Instruct 4-bit](https://huggingface.co/mlx-community/Qwen2.5-Coder-0.5B-Instruct-4bit/tree/6b16732e5af5cd9bd600186ad59fa618867ef7a4).
Allow about 700 MiB in the ignored `.deployment/mlx/` directory.

```sh
sh scripts/mlx.sh install
sh scripts/mlx.sh serve
```

Serving uses the CPU and local weights with Hub network access disabled.
Use Ctrl+C to stop it. The single-request server accepts text chat only,
up to 1,536 templated prompt tokens, 256 generated tokens and 32 KiB of JSON.
It supports temperature, streaming and optional stream usage. Use the
cloud route for tools and long prompts. The local endpoint trusts local
processes. Keep it on loopback and out of public gateways.

```sh
curl -fsS http://127.0.0.1:8081/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"mlx-community/Qwen2.5-Coder-0.5B-Instruct-4bit","messages":[{"role":"user","content":"Reply READY"}],"max_tokens":8}'
```

On the test M4 Pro, a 35-token prompt with 64 output tokens took 6.13 s
end to end. Sampled process RSS was about 460 MiB afterward. Native macOS
does not enforce the Docker laptop memory cap. Keep the local workload
small and monitor memory when running other models.
