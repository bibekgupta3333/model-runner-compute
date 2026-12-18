#!/bin/bash
# Run as root from /opt/model-runner on the existing gateway host.
set -euo pipefail
umask 077
[[ $(cat /sys/class/dmi/id/product_name) == r8i.2xlarge ]]
[[ -s nginx/private/auth.conf && -s fast.jinja ]]
file=qwen2.5-coder-0.5b-instruct-q4_0.gguf
digest=9739055e046d62a937e5b7879012209ef40ebea8a1569a96028de491f3f091d5
if [ ! -e "$file" ]; then
  curl -fsSL --retry 2 "https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/resolve/ebb2015119c907b064c512bf053e945850b5875f/$file" -o "$file.partial"
  echo "$digest  $file.partial" | sha256sum -c -
  mv "$file.partial" "$file"
fi
echo "$digest  $file" | sha256sum -c -
test -f fast.token || openssl rand -hex 32 > fast.token
grep -Eq '^[0-9a-f]{64}$' fast.token
docker compose -f compose.ec2-fast.yaml up -d --wait --wait-timeout 90
printf '"127.0.0.1:8083" "Bearer %s";\n' "$(cat fast.token)" > nginx/private/fast.runner
docker compose -f compose.nginx.yaml exec -T nginx nginx -t
docker compose -f compose.nginx.yaml exec -T nginx nginx -s reload
