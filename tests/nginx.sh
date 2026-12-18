#!/bin/sh
# Integration test with simulated loopback runners inside an isolated container.
set -eu
tmp=$(mktemp -d)
name="mrc-gateway-test-$$"
cleanup() {
    docker rm -f "$name" >/dev/null 2>&1 || true
    rm -rf "$tmp"
}
trap cleanup EXIT
cp nginx/init.sh "$tmp/"
COLI_API_KEY=mock sh "$tmp/init.sh" 127.0.0.1 2>"$tmp/openssl.log" || { cat "$tmp/openssl.log"; exit 1; }
sed '/^http {/a\
    include /etc/nginx/mocks.conf;
' nginx/nginx.conf > "$tmp/nginx.conf"
echo '"127.0.0.1:8083" "Bearer fastmock";' > "$tmp/private/fast.runner"
for port in 8000 8083 11434 30000; do
    echo "server { listen 127.0.0.1:$port; return 200 \"$port:\$uri:\$http_authorization\"; }"
done > "$tmp/mocks.conf"
docker run -d --name "$name" -p 127.0.0.1::8443 --memory 128m \
    -v "$tmp:/etc/nginx:ro" --entrypoint nginx nginx:stable-alpine -g 'daemon off;' >/dev/null
sleep 1
url=https://$(docker port "$name" 8443/tcp) || { docker logs "$name"; exit 1; }
request() {
    curl --cacert "$tmp/private/tls.crt" --max-time 5 -sS "$@"
}
key="Authorization: Bearer $(cat "$tmp/private/token")"
test "$(request --retry 3 --retry-connrefused -o /dev/null -w '%{http_code}' "$url/v1/models")" = 401
test "$(request -H "$key" "$url/v1/models")" = '8000:/v1/models:Bearer mock'
test "$(request -H "$key" "$url/colibri/v1/models")" = '8000:/v1/models:Bearer mock'
test "$(request -H "$key" "$url/fast/v1/models")" = '8083:/v1/models:Bearer fastmock'
test "$(request -o /dev/null -w '%{http_code}' "$url/fast/v1/models")" = 401
test "$(request -H "$key" "$url/ollama/v1/models")" = '11434:/v1/models:'
test "$(request -H "$key" -d '{}' "$url/sglang/v1/chat/completions")" = '30000:/v1/chat/completions:'
test "$(request -H "$key" -o /dev/null -w '%{http_code}' "$url/api/pull")" = 404
mv "$tmp/private/fast.runner" "$tmp/private/fast.disabled"
docker exec "$name" nginx -s reload
sleep 1
test "$(request -H "$key" -o /dev/null -w '%{http_code}' "$url/fast/v1/models")" = 404
test "$(request -H "$key" "$url/v1/models")" = '8000:/v1/models:Bearer mock'
echo "Gateway tests passed"
