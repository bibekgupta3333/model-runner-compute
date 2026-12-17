#!/bin/sh
# Run once on the VM. Existing keys and certificates are never overwritten.
set -eu
umask 077
cd "$(dirname "$0")"
ip=${1:?Supply the VM public IPv4 address}
case "$ip" in *[!0-9.]*|'') echo "Expected IPv4 address" >&2; exit 1;; esac
case "${COLI_API_KEY:-}" in *[!a-zA-Z0-9_-]*) echo "Expected a URL-safe Colibri key" >&2; exit 1;; esac
mkdir private
openssl rand -hex 32 > private/token
openssl req -x509 -newkey rsa:2048 -nodes -days 90 -subj "/CN=$ip" \
    -addext "subjectAltName=IP:$ip" -keyout private/tls.key -out private/tls.crt
cat > private/auth.conf <<CONF
map \$http_authorization \$authorized {
    default 0;
    "~^Bearer $(cat private/token)$" 1;
}
map \$runner \$backend_auth {
    default "";
    "127.0.0.1:8000" "Bearer ${COLI_API_KEY:-}";
}
CONF
