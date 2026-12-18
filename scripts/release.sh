#!/bin/bash
# Run on a dedicated VM, in /opt/model-runner.
set -euo pipefail
umask 077
engine=$1 model=$2 ip=$3 gateway=$4 idle=$5
exec 9>/run/model-runner-release.lock
flock -n 9 || exit 1
if systemctl is-active --quiet model-runner-idle.timer; then
    systemctl disable --now model-runner-idle.timer
fi
available_mb=$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)
required_mb=3500
case "$engine:$model" in
    colibri:*) required_mb=28000;;
    sglang:*) required_mb=14000;;
    ollama:qwen3-coder:30b) required_mb=50000;;
esac
if (( available_mb < required_mb )); then
    echo "Select a larger VM for $model (minimum $required_mb MiB available to Linux)" >&2
    exit 1
fi
bash scripts/bootstrap.sh
if [[ $engine == sglang ]]; then
    grep -qw amx_bf16 /proc/cpuinfo || { echo 'SGLang needs AMX BF16'; exit 1; }
fi
if [[ ! -e .env ]]; then
    echo "COLI_API_KEY=$(openssl rand -hex 32)" > .env
fi
set -a
source .env
set +a
case "$engine" in
    ollama)
        file=compose.yaml port=11434
        export MODEL="$model" CPUS=4 MEMORY_BYTES=4000000000 CONTEXT_LENGTH=2048
        if (( $(nproc) < 4 )); then CPUS=$(nproc); fi
        if [[ $model == qwen3-coder:30b ]]; then
            export MEMORY_BYTES=48000000000 CONTEXT_LENGTH=65536
        fi
        ;;
    sglang)
        file=compose.sglang.yaml port=30000
        export SGLANG_MODEL="$model"
        ;;
    colibri)
        file=compose.colibri.yaml port=8000
        export COLIBRI_GGUF=/opt/model-runner/qwen3-coder.gguf
        if [[ $(cat /sys/class/dmi/id/product_name 2>/dev/null || true) == r8i.2xlarge ]]; then
            # Dedicated instance. Zero removes the Docker memory limit.
            export COLIBRI_CPUS="$(nproc)" COLIBRI_MEMORY=0 COLIBRI_CONTEXT=262144
            # 90,650 tokens at 96 KiB/token need about 8.3 GiB of reusable KV.
            export COLI_PREFIX_STORE_MB=10240
            # Reuse short coding turns after another request takes the slot.
            export COLI_PREFIX_STORE_BLOCK=32 COLI_PARK_MIN=128
        fi
        digest=1194192cf2a187eb02722edcc3f77b11d21f537048ce04b67ccf8ba78863006a
        if [[ ! -f $COLIBRI_GGUF ]]; then
            curl --retry 3 -fLsS "https://registry.ollama.ai/v2/library/qwen3-coder/blobs/sha256:$digest" -o weights.partial
            echo "$digest  weights.partial" | sha256sum -c -
            chmod 644 weights.partial
            mv weights.partial "$COLIBRI_GGUF"
        fi
        ;;
    *) exit 2;;
esac
# Only switch projects created by this controller. Cached weights survive.
if [[ -s active ]]; then
    read -r previous _ < active
    if [[ $previous != "$engine" ]]; then
        docker compose -p "mrc-$previous" -f "$previous.yaml" down
    fi
fi
docker compose -p "mrc-$engine" -f "$file" config > "$engine.yaml"
dc=(docker compose -p "mrc-$engine" -f "$engine.yaml")
"${dc[@]}" up -d --build --wait --wait-timeout 1200
if [[ $engine == ollama ]]; then
    "${dc[@]}" exec -T ollama ollama show "$model" >/dev/null 2>&1 ||
        "${dc[@]}" exec -T ollama ollama pull "$model" >pull.log 2>&1
fi
docker update --restart unless-stopped "$("${dc[@]}" ps -q "$engine")" >/dev/null
echo "$engine $model $port" > active
python3 client.py --model "$model" --port "$port"
if [[ $gateway == true ]]; then
    if [[ ! -d nginx/private ]]; then sh nginx/init.sh "$ip" 2>gateway-init.log; fi
    docker compose -f compose.nginx.yaml up -d --force-recreate
elif [[ $gateway == false ]]; then
    docker compose -f compose.nginx.yaml down
fi
if [[ $idle != keep ]]; then
    echo "$idle" > idle-minutes
fi
if [[ -e idle-minutes && $(cat idle-minutes) != 0 ]]; then
    minutes=$(cat idle-minutes)
    cat >/etc/systemd/system/model-runner-idle.service <<UNIT
[Unit]
Description=Check dedicated inference VM activity
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /opt/model-runner/scripts/idle.py --minutes $minutes
UNIT
    cat >/etc/systemd/system/model-runner-idle.timer <<UNIT
[Timer]
OnActiveSec=60s
OnUnitActiveSec=60s
AccuracySec=5s
[Install]
WantedBy=timers.target
UNIT
    systemctl daemon-reload
    systemctl enable --now model-runner-idle.timer
fi
