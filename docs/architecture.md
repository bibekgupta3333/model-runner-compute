# Architecture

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

The optional [Nginx gateway](nginx.md) terminates TLS on port 8443 and
authenticates requests before routing model lists and streaming chat to
loopback. It strips client credentials and supplies Colibri's own key only
on Colibri routes. Keep SSH forwarding for single-user access. The named volume survives
container replacement and includes Ollama state. Deleting the VM disk can
lose this cache.
