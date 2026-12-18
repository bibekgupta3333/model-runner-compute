# Stream and replay benchmark

Start the optimizer with a positive cache TTL. From the repository root
run one pair, five pairs or a continuous local measurement.

```sh
python3 scripts/optimizer_bench.py
python3 scripts/optimizer_bench.py --model runner-auto --pairs 5 --interval 30
python3 scripts/optimizer_bench.py --pairs 0 --interval 300 >> .deployment/optimizer-bench.jsonl
```

The client connects only to `127.0.0.1:8787` by default. Set `--port` for a
different optimizer port. It reads `.deployment/optimizer/client.token`.
The default model uses the cloud gateway and can incur charges. Use
`--model runner-local` for local-only MLX. Stop continuous tests with Ctrl-C.
Each pair uses two serial requests and waits the specified number of seconds
before starting another pair.

Each JSON line contains `first` and `second` measurements. A fresh tag in
a short counting prompt creates a new exact-cache key. A miss may still
benefit from backend prefix caching. A verified hit requires a miss, a
hit on the same route and matching stream bytes. The benchmark checks
replay fidelity, not answer quality. Each pair occupies a response cache
entry and can evict older entries.

Compare `first_text_s` and `elapsed_s` in seconds. On misses,
`tokens_per_s` includes prompt time. The `decode_tokens_per_s` estimate
assumes the first text chunk contains one token. Both rates are null for
hits because replay generates no tokens. Usage on hits reflects the
original response. Missing usage also prevents rate estimates.

Finite runs exit with status 1 if any pair fails validation or encounters
an error. Error records suppress response contents. Check credentials,
port, route availability and cache TTL before retrying.
