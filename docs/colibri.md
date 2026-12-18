# Colibri on CPU

The [pinned Colibri source](https://github.com/JustVugg/colibri/tree/3f367b9bd0b426db1856948c0df94219e1b1a0b7)
builds the Qwen engine for the host CPU. On a dedicated AWS r8i.2xlarge,
`scripts/release.sh` serves Qwen3-Coder-30B-A3B Q4_K_M with eight threads,
all eight vCPUs, no Docker memory limit and 262,144 tokens shared between
input and output. The FP16 attention cache can use 24 GiB at full context.
Memory is shared with Linux and Nginx. Use streaming for long CPU requests.

The AWS release budgets an additional 10 GiB for reusable prompt prefixes.
It saves turns of at least 128 tokens and stores prefixes in 32-token blocks.
These settings help when OpenCode interrupts a coding task with another request.
At 96 KiB per token, a 90,650-token prefix needs about 8.3 GiB. Reuse
depends on matching tokens from the start and available cached blocks.
Cold prompts still require processing. Restarting the engine clears the cache.

Standalone Compose defaults to four CPUs, 26 GiB RAM and 8,192 tokens.
To match the AWS release on the same hardware, export `COLIBRI_CPUS=8`,
`COLIBRI_MEMORY=0`, `COLIBRI_CONTEXT=262144`, `COLI_PREFIX_STORE_MB=10240`,
`COLI_PREFIX_STORE_BLOCK=32` and `COLI_PARK_MIN=128`
before starting Compose.
Both profiles use 128 expert slots per layer. Other model families may require
a different binary, prompt template and resource plan.

## Small local test on Apple Silicon

Use Docker Desktop and keep port 8000 free. The local override limits the
container to two CPUs, 1 GB RAM and 1,024 tokens. The Docker build needs
additional space. The [Qwen3.5-0.8B GGUF](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF)
download is 533 MB. Run these commands from the repository root.

```sh
export COLIBRI_GGUF="$(mktemp -d)/small.gguf"
export COLI_API_KEY="$(openssl rand -hex 32)"
local_colibri_compose() {
  docker compose -f compose.colibri.yaml -f compose.colibri.local.yaml "$@"
}
curl -fL https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/6ab461498e2023f6e3c1baea90a8f0fe38ab64d0/Qwen3.5-0.8B-Q4_K_M.gguf -o "$COLIBRI_GGUF" &&
  echo "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517  $COLIBRI_GGUF" | shasum -a 256 -c - &&
  local_colibri_compose up -d --build --wait &&
  python3 client.py --port 8000 --model qwen3.5-0.8b --prompt 'What is 6 times 7?'
python3 benchmark.py --port 8000 --model qwen3.5-0.8b
local_colibri_compose down
unset COLI_API_KEY
```

On an M4 Pro, three 64-token streams measured 28.15, 33.48 and 33.84
tokens/s. The repeated prompt benefited from caching. Peak memory reached
the container limit without an OOM kill. Keep prompts short.

## Install on the VM

Use a separate directory with `compose.colibri.yaml` and `colibri/Dockerfile`.
Build on the target x86-64 machine. Provide a single uncompressed GGUF
readable by UID 10001. To reuse Ollama weights, inspect the manifest for
`qwen3-coder:30b`, locate its model layer digest and use the absolute host
path to `models/blobs/sha256-<hex>` under the Ollama volume. Keep that
blob available. If Ollama replaces it, update the path and recreate Colibri.

Run once from the deployment directory. Use sudo for Docker if required.

```sh
umask 077
test ! -e .env && {
  echo 'COLIBRI_GGUF=/absolute/path/to/qwen3-coder.gguf'
  echo "COLI_API_KEY=$(openssl rand -hex 32)"
} > .env
# Replace the example path in .env before starting.
docker compose -f compose.colibri.yaml up -d --build --wait --wait-timeout 600
```

The service imports metadata into ephemeral storage on each start. Keep
the key private. Docker administrators can inspect the environment. Do
not share rendered Compose output. Use `docker compose -f compose.colibri.yaml
down` to stop only Colibri. Rerun the startup command after a VM reboot.

## Access from the workstation

For the existing deployment in `~/model-runner-colibri`, replace `HOST`
with the VM address or SSH alias. Use your configured identity or add
`-i PATH_TO_KEY` to both SSH commands. Keep the first terminal open.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8000:127.0.0.1:8000 ubuntu@HOST
```

In a second terminal, from the repository root, load the key without
printing it. Disable shell tracing before handling credentials.

```sh
set +x
COLI_API_KEY=$(ssh ubuntu@HOST 'cd ~/model-runner-colibri && . ./.env && printf %s "$COLI_API_KEY"')
export COLI_API_KEY
python3 client.py --port 8000 --model qwen3-coder-30b --prompt 'Write a Python sum function.'
python3 benchmark.py --port 8000 --model qwen3-coder-30b
unset COLI_API_KEY
```

The clients send the bearer key only to port 8000. Use a trusted tunnel.
The API base is `http://127.0.0.1:8000/v1`. On EC2, unauthenticated model
discovery returned 401. Authenticated discovery, chat, streaming and a
structured tool call passed. The test inspected the call without executing it.

## Measurements on r8i.2xlarge

Run `python3 benchmark.py --port 8000 --model qwen3-coder-30b --alternating`
with the backend key exported as above. Sample 3 introduces a 566-token
prompt and sample 5 repeats it after a short coding question. Start with a
fresh cache for a cold measurement. The benchmark reports end-to-end
`tokens_per_s` and estimates `decode_tokens_per_s` after the first text chunk.
Streaming may combine tokens in a chunk.

On AWS, sample 5 dropped from 11.21 s to 5.01 s for the same 96 generated
tokens after tuning prefix reuse. Time to first text fell from 6.408 s
to 0.012 s. Decode alone measured 19.77 and 19.01 tokens/s respectively.
This measures a cache hit. A new long prompt still needs a full first pass.

### Earlier engine comparison

Three sequential requests per engine used a repeated binary-search prompt
and 64 output tokens. Time to first text starts before HTTP submission.
Throughput divides reported completion tokens by total request time,
including prompt processing. Results were measured on VM loopback.

| Engine and model | First text, sample 1 | First text, samples 2–3 | Tokens/s, samples 2–3 |
|---|---:|---:|---:|
| Colibri Qwen3-Coder 30B | 3.071 s | 0.007 / 0.007 s | 17.39 / 17.24 |
| Ollama Qwen3-Coder 30B | 63.474 s | 0.090 / 0.089 s | 12.03 / 11.59 |
| SGLang Qwen2.5-Coder 1.5B | 0.096 s | 0.078 / 0.100 s | 12.64 / 11.17 |

Ollama loaded weights on demand with eight CPUs and a 65,536-token context.
Colibri had already started and used the same GGUF. Repeated inputs can
hit prefix caches. SGLang used different weights and some requests overlapped
other checks. These short samples cannot predict long OpenCode sessions.
Colibri used about 17.7 GiB after inference. Keep large workloads sequential.
