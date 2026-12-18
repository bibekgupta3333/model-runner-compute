#!/bin/bash
# Dedicated Ubuntu VM only. Run as root after cloud-init.
set -euo pipefail
if ! docker compose version >/dev/null 2>&1; then
    install -d -m 0755 /etc/apt/keyrings
    curl --retry 3 -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable" > /etc/apt/sources.list.d/docker.list
    export DEBIAN_FRONTEND=noninteractive
    apt-get -qq -o Acquire::Retries=3 update
    apt-get -qq -o DPkg::Lock::Timeout=180 install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin docker-buildx-plugin
fi
systemctl enable --now docker
docker compose version
