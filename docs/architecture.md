# Architecture

## Managed deployment

`deploy.py` calls a Terraform root under `infrastructure/` to create one
dedicated VM and restricted ingress. After cloud-init, it sends an explicit
file list over SSH. The host runs Docker Compose under `/opt/model-runner`.
`registry.json` selects a runner at deployment time. Switching engines stops
the previous managed project and keeps its cache. Only the selected engine
is expected to answer on the optional gateway. See [operations](deployment.md).

```text
Laptop client or OpenCode
    │  HTTP on 127.0.0.1:11434
    │  optional SSH tunnel to VM loopback
    ▼
Docker host loopback → Ollama container → CPU inference
                             │
                             └── models volume at /root/.ollama
```

## Colibri on CPU

[Colibri](colibri.md) uses a separate Compose project on loopback port
8000. A non-root gateway verifies bearer tokens and passes requests to
the Qwen engine. It reads a single GGUF file through a read-only mount.
Only the weights can be shared with Ollama. Each process allocates its
own inference buffers. Combined container limits exceed the test VM's
physical RAM, so schedule heavy workloads sequentially.

## SGLang on Xeon

The [SGLang deployment](sglang.md) uses a separate Compose project, network
and weights volume. Its server loads a single checkpoint during startup and
exposes an OpenAI-compatible API on host loopback port 30000. Clients choose
the server by URL. Both containers share physical host resources.

## Ollama startup and inference

`make up` checks the resolved Compose configuration, waits for the Ollama
inventory endpoint, then pulls the configured tag if absent. Model loading
happens on demand. A healthy container can still lack enough memory for a
completion. The smoke test reads the running container’s model and published
port and checks for a nonempty response.

One model can be loaded at a time with one parallel request. Other installed
models remain selectable by API callers. Switching models can cause reloads.
The Python client is optional. Requests go directly to Ollama, which handles
both streaming and ordinary responses.

## Access and persistence

Ollama listens on the container network. Docker publishes the port only on
host loopback. Local users and containers on the same network can access
model management as well as inference. Keep the host and network trusted.
Cloud inference is disabled. Image and model downloads still require egress.

Use SSH forwarding for single-user access. For shared access, choose an
authenticated HTTPS gateway and keep the runners on loopback.

- The [Caddy example](https.md) serves Ollama discovery and chat on port
  443 with an optional redirect from port 80.
- The [Nginx gateway](nginx.md) serves model lists and streaming chat for
  Colibri, Ollama and SGLang on port 8443. It strips client credentials
  and supplies Colibri's own key only on Colibri routes.

Restrict routes and request sizes, test streaming and timeouts, and avoid
logging prompts. The named volume preserves Ollama state across container
replacement. Deleting the VM disk can lose this cache.
