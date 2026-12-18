#!/bin/sh
# Certbot runs this hook as root for every renewed lineage on the VM.
set -eu
[ "${RENEWED_LINEAGE:-}" = /etc/letsencrypt/live/model-runner ] || exit 0
cd /opt/model-runner
umask 077
dest=nginx/private
gateway() {
    docker compose -f compose.nginx.yaml exec -T nginx nginx "$@"
}
install -m 600 "$RENEWED_LINEAGE/privkey.pem" "$dest/tls.key.new"
install -m 644 "$RENEWED_LINEAGE/fullchain.pem" "$dest/tls.crt.new"
cp -p "$dest/tls.key" "$dest/tls.key.old"
cp -p "$dest/tls.crt" "$dest/tls.crt.old"
mv "$dest/tls.key.new" "$dest/tls.key"
mv "$dest/tls.crt.new" "$dest/tls.crt"
if gateway -t && gateway -s reload; then
    rm -f "$dest/tls.key.old" "$dest/tls.crt.old"
else
    mv "$dest/tls.key.old" "$dest/tls.key"
    mv "$dest/tls.crt.old" "$dest/tls.crt"
    exit 1
fi
