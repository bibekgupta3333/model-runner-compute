# SGLang on Intel Xeon CPUs

Use the [SGLang Xeon runtime](https://docs.sglang.io/docs/hardware-platforms/cpu_server)
on a Linux host with AMX BF16. The example targets an EC2 r8i.2xlarge with
8 vCPUs and 64 GiB RAM. Verify that CPU IDs 0–3 represent distinct cores
with `lscpu -e=CPU,CORE,SOCKET,NODE`. Adjust the binding for other hosts.
Keep this profile off the laptop.

## Deploy

Use a separate directory containing [compose.sglang.yaml](../compose.sglang.yaml).
The example allows four CPUs, 16 GiB RAM, one active request and 8,192 tokens
of context. Allow outbound HTTPS for the image and model downloads.

```sh
grep -m1 -o 'amx_[a-z0-9]*' /proc/cpuinfo
docker compose -f compose.sglang.yaml up -d --wait --wait-timeout 600
curl -fsS http://127.0.0.1:30000/v1/models
```

Use sudo for Docker if required. Inspect startup with
`docker compose -f compose.sglang.yaml logs --tail 50`. After a host reboot,
rerun the startup command. Stop this service and preserve its cache with
`docker compose -f compose.sglang.yaml down`. This leaves the VM running.

## Connect

Keep port 30000 private. The endpoint has no API key check. Forward it from
a trusted workstation and keep the SSH session open.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:30000:127.0.0.1:30000 ubuntu@HOST
```

From another terminal in the repository, test the model.

```sh
python3 client.py --port 30000 --model Qwen/Qwen2.5-Coder-1.5B-Instruct \
  --prompt 'Write a Python function that adds two integers.'
```

Use the [chat and streaming examples](api.md) with base URL
`http://127.0.0.1:30000` and the ID returned by `/v1/models`. For OpenCode,
use an OpenAI-compatible provider with base URL ending in `/v1`. This small
profile tests chat. Evaluate context length and tool calling separately.
On the tested Xeon image, an OpenAI package import failed during startup
for `/v1/responses`. Use `/v1/chat/completions` for both regular and streaming
chat. Both passed an SSH-forwarded test on the r8i.2xlarge.

## Switch checkpoints

Set `SGLANG_MODEL` in the deployment directory’s `.env` to a supported
Hugging Face repository ID and rerun the deployment commands. This replaces
the running model and interrupts requests. Restore the previous value and
redeploy to roll back. Check CPU kernel support, weight format, context,
license and combined host memory before switching. Ollama tags use a
different registry. The two services maintain separate caches.
