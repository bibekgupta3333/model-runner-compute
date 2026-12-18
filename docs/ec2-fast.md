# Fast EC2 replies

Start a fresh session with `opencode --agent runner-ec2-fast`. This
tool-free agent sends prompts directly to the EC2 HTTPS gateway. It uses
Qwen2.5-Coder 0.5B Q4_0 with an 8,192-token context and 768-token OpenCode
output budget. Review drafts carefully. Use the default `runner-code`
agent for repository edits, tools and longer reasoning.

## Measurements

Three serial HTTPS requests per model used the binary search prompt from
`benchmark.py` with a different variable name per request, temperature
zero and 128 generated tokens. Both models were resident on the same
CPU-only r8i.2xlarge. The client reused a TLS connection per model.

| Model | First text | Total | Estimated decode tokens/s |
|---|---:|---:|---:|
| 0.5B | 0.073–0.197 s | 0.914–1.085 s | 141–151 |
| 30B | 0.226–0.598 s | 6.111–6.461 s | 20.7–21.7 |

These short streams measure speed only. OpenCode adds startup and prompt
processing. Both services share eight vCPUs. Simultaneous requests compete
for CPU and the small service has a 2 GiB memory limit.

## Install on an existing gateway

Use the current `nginx/nginx.conf` and a trusted TLS certificate. Generate
the shared chat template from the repository root.

```sh
python3 -c 'from scripts.fast_mac import CHAT_TEMPLATE; print(CHAT_TEMPLATE)' > fast.jinja
```

Copy `fast.jinja`, `compose.ec2-fast.yaml` and `scripts/ec2-fast.sh`
to matching paths under `/opt/model-runner`. On the VM run
`sudo bash scripts/ec2-fast.sh` from that directory. The script verifies
the weights, starts llama.cpp on loopback and reloads Nginx. The gateway
uses its existing client token and a separate internal key. Keep port 8083
private. Repeat installation after replacing the VM.

On the workstation, use the [optimizer profile](optimizer.md) with the
existing `nginx/private/client.token`. Replace the example IP with your
trusted gateway. Skip restore for a fresh profile. Include `--fast` to
retain the optional Mac agent.

```sh
python3 scripts/optimizer-profile.py restore
python3 scripts/optimizer-profile.py install --fast --ec2-fast 203.0.113.10
opencode --agent runner-ec2-fast
```

To disable the route, rename `nginx/private/fast.runner` to
`nginx/private/fast.disabled` on the VM, reload Nginx with
`docker compose -f compose.nginx.yaml exec -T nginx nginx -s reload`,
then run `docker compose -f compose.ec2-fast.yaml down`.
