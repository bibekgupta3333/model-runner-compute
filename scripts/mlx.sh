#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
root="$PWD/.deployment/mlx"
python="$root/venv/bin/python"
weights="$root/model"
revision=6b16732e5af5cd9bd600186ad59fa618867ef7a4
digest=162e6341bc937d1880cc7f76fbb80831f4fb30684345c59a7b055a5c716d25bd
url="https://huggingface.co/mlx-community/Qwen2.5-Coder-0.5B-Instruct-4bit/resolve/$revision"
if [ "$(uname -s)-$(uname -m)" != Darwin-arm64 ]; then
    echo "Requires Apple Silicon macOS." >&2
    exit 1
fi

verify_model() {
    echo "$digest  $1" | shasum -a 256 -c -
}

case "${1:-serve}" in
    install)
        mkdir -p "$weights"
        if [ ! -x "$python" ]; then
            uv venv --python 3.12 "$root/venv"
        fi
        uv pip install --no-cache --python "$python" --only-binary :all: mlx-lm==0.32.2
        for file in config.json merges.txt model.safetensors.index.json special_tokens_map.json \
                    tokenizer.json added_tokens.json tokenizer_config.json vocab.json model.safetensors; do
            if [ "$file" = model.safetensors ] && [ -f "$weights/$file" ] && verify_model "$weights/$file"; then
                continue
            fi
            curl -q -fsSL --retry 2 --proto '=https' "$url/$file" -o "$weights/$file.part"
            if [ "$file" = model.safetensors ]; then verify_model "$weights/$file.part"; fi
            mv "$weights/$file.part" "$weights/$file"
        done
        ;;
    serve)
        if [ ! -x "$python" ] || [ ! -f "$weights/model.safetensors" ]; then
            echo "Run sh scripts/mlx.sh install first." >&2
            exit 1
        fi
        verify_model "$weights/model.safetensors"
        export HF_HUB_OFFLINE=1 HF_HOME="$root/hf"
        exec "$python" scripts/mlx_server.py "$weights"
        ;;
    *) echo "Usage: sh scripts/mlx.sh [install|serve]" >&2; exit 2;;
esac
