#!/bin/bash
# Run from the dedicated Colibri VM directory with benchmark.py and the GGUF.
set -euo pipefail
[[ $(cat /sys/class/dmi/id/product_name) == r8i.2xlarge ]] || exit 2
[[ -f qwen3-coder.gguf && -f benchmark.py ]] || exit 2
export COLI_API_KEY
COLI_API_KEY=$(openssl rand -hex 32)
id=
cleanup() {
    if [[ -n $id ]]; then docker stop -t 2 "$id" >/dev/null || true; fi
}
trap cleanup EXIT
for lookup in 0 1; do
    if ss -Hnt state established '( sport = :8000 )' | grep -q .; then
        echo "Live runner is busy. Retry when idle." >&2
        exit 1
    fi
    (( $(awk '/MemAvailable/{print int($2 / 1024)}' /proc/meminfo) > 28000 )) || exit 1
    id=$(docker run -d --rm --network none --cpus 8 --memory 26g --memory-swap 26g \
        -v "$PWD/qwen3-coder.gguf:/model.gguf:ro" -v "$PWD/benchmark.py:/bench.py:ro" \
        -e COLI_API_KEY -e OMP_NUM_THREADS=8 -e COLI_LOOKUP="$lookup" \
        --entrypoint sh mrc-colibri:3f367b9 -ec '
        python3 coli import /model.gguf --out /tmp/model --mode link
        exec python3 coli serve --model /tmp/model --model-id qwen3-coder-30b \
            --gpu none --host 127.0.0.1 --port 8000 --ctx 8192 --cap 128')
    for i in {1..60}; do
        if docker exec "$id" python3 -c 'import socket; socket.create_connection(("127.0.0.1",8000),1).close()' 2>/dev/null; then break; fi
        sleep 1
    done
    echo "COLI_LOOKUP=$lookup" >&2
    docker exec "$id" python3 /bench.py --port 8000 --model qwen3-coder-30b
    cleanup
    id=
done
