# System requirements and operations

## Resource planning

Use r8i.2xlarge on AWS and [12-vCPU N4 with 250 GiB](deployment.md#google-compute-engine-n4)
on Google Cloud. Leave memory and CPU
for the OS, Docker and other services. Docker quotas limit the container
and do not resize a VM. No GPU or GPU drivers are needed.

| Host example | Starting configuration | Intended workload |
|---|---|---|
| Apple M4 Pro with Docker Desktop | Defaults, 2 CPUs and 1 GB | Short API checks |
| 4 vCPU, 8 GB Linux | Defaults with CPUS=3 and MEMORY_BYTES=4000000000 | Small-model evaluation |
| 12 vCPU, 64 GB Linux | .env.vm.example | OpenCode evaluation |

Use decimal bytes for memory. The swap-inclusive limit equals the memory
limit. Larger contexts need more cache memory. A model download size alone
cannot predict runtime usage. Use persistent storage with room for weights,
image layers, logs and upgrades. Budget at least 40 GB free for the VM example.

## Operate and troubleshoot

1. Check `df -h .`, `docker system df` and `docker info` before downloading.
2. Run `make check` to validate Compose settings. Run `make up` to start and
   populate the cache. Run `make smoke` to verify generation.
3. Check `docker compose logs --tail 50 ollama` and `docker stats --no-stream`.
   Run `docker compose exec ollama ollama ps` after a request to see placement.
4. For memory failures, lower the context or choose a smaller model.
   For slow responses, measure cold and warm latency with representative
   prompts. The sample client times out after 120 seconds of socket inactivity.
5. To refresh a cached tag, run `docker compose exec ollama ollama pull TAG`.
   Record the model ID from `docker compose exec ollama ollama list` before
   upgrades. Tags can change. Use `ollama rm TAG` inside the container only
   for models you intend to delete.

## Laptop verification

On an M4 Pro with 24 GB RAM, Docker Desktop ran the ARM64 image (2.57 GB)
and Qwen2.5 0.5B (about 398 MB). The CPU quota was two cores. The measured
memory ceiling was 999,997,440 bytes after page rounding. Peak usage including
file cache reached that ceiling during setup, with zero OOM kills. Short
non-streaming requests, streaming through the final marker, model listing
and a restart with cached weights passed. This test does not measure coding
quality, sustained load or VM throughput.
