# Qwen3-Coder 30B on four TPU v5e chips

On 2026-12-18, one Cloud TPU VM in `us-west4-a` served
[Qwen3-Coder-30B-A3B-Instruct-FP8](https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8/tree/dcaee4d4dfc5ee71ad501f01f530e5652438fde0)
on loopback. The trial used `v5litepod-4`, runtime `v2-alpha-tpuv5-lite`
and vLLM's TPU image. Compute Engine rejected the initial launch due to
global GPU quota, and the Cloud TPU API reported insufficient capacity
in Iowa. The first Las Vegas attempt stalled during disk writes.
The successful retry staged the checkpoint in a 40 GiB tmpfs at `/models`
while pulling the container image. The model directory was mounted
read-only at `/weights` in the container.

## Server settings

The following command ran inside the TPU container. It does not create a VM.

```sh
vllm serve /weights --served-model-name qwen3-coder-30b \
  --host 127.0.0.1 --port 8000 --tensor-parallel-size 4 \
  --max-model-len 2048 --max-num-seqs 1 --max-num-batched-tokens 2048 \
  --enforce-eager
```

## Sequential streaming results

The client sent temperature-zero requests to `/v1/chat/completions`
with streaming usage enabled. Each coding prompt used the form
`Write a Python {task} function with a docstring and two tests.`
and stopped at 96 generated tokens. Decode speed estimates divide the
tokens after the first by the interval from first content to stream end.

| Task | Output tokens | First content (s) | Total (s) | Decode tokens/s |
|---|---:|---:|---:|---:|
| Warm-up | 2 | 15.710 | 15.716 | Too short |
| Binary search | 96 | 16.087 | 16.729 | 148.16 |
| Merge sort | 96 | 0.019 | 0.662 | 147.74 |
| Breadth first search | 96 | 0.018 | 0.664 | 147.03 |
| Python expression check | 34 | 16.594 | 16.818 | 147.64 |

The median coding decode rate was 6.8 times the earlier 21.7 tokens/s
on AWS Colibri Q4. Precision, hardware and serving engines differed.
The three coding requests together took 18.055 seconds, including first
content delays, versus 14.411 seconds in the AWS repeat. Warm-up alone
did not prevent later stalls. This trial did not isolate their cause.

The model answered five of six Python expressions correctly. It gave
even squares for `[x*x for x in range(6) if x%2]`. Generated functions
were not executed. OpenCode, WAN latency, tool calls, concurrency and
long contexts were outside this test.
