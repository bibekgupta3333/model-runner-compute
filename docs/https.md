# Expose the API over HTTPS

Use an authenticated reverse proxy when a client such as OpenCode on a laptop
must reach a remote VM without an SSH tunnel. Keep the Compose port bound to
`127.0.0.1` and forward only inference and discovery routes.

Ollama does not authenticate requests. Do not publish port `11434` directly.
Use a DNS name that resolves to the VM's public IP and a TLS certificate for
that name. Let's Encrypt refuses certificates for Amazon's shared
`*.compute.amazonaws.com` names; use your own domain or a wildcard DNS service
that resolves to the public IP.

## Example with Caddy

The [example Caddyfile](Caddyfile.example) requires a bearer token, allows only
`GET /api/tags`, `GET /v1/models`, `POST /api/show` and
`POST /v1/chat/completions`, and proxies them to loopback Ollama. It also uses
the TLS-ALPN challenge so only inbound TCP 443 is required.

On Debian or Ubuntu, install Caddy from its official repository, then run:

```sh
sudo install -d -m 750 /etc/caddy
sudo sh -c 'printf "OLLAMA_API_KEY=%s\n" "$(openssl rand -hex 24)" > /etc/caddy/ollama.env'
sudo chmod 600 /etc/caddy/ollama.env
sudo install -m 640 -g caddy docs/Caddyfile.example /etc/caddy/Caddyfile
sudo mkdir -p /etc/systemd/system/caddy.service.d
sudo tee /etc/systemd/system/caddy.service.d/override.conf >/dev/null <<'EOF'
[Service]
EnvironmentFile=/etc/caddy/ollama.env
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now caddy
```

Replace `inference.example.com` in `/etc/caddy/Caddyfile` with your DNS name
before starting Caddy.

Verify authentication and route filtering:

```sh
export OLLAMA_API_KEY="$(sudo sed -n 's/^OLLAMA_API_KEY=//p' /etc/caddy/ollama.env)"
base=https://inference.example.com

curl -s -o /dev/null -w '%{http_code}\n' "$base/v1/models"  # 401
curl -fsS -H "Authorization: Bearer $OLLAMA_API_KEY" "$base/v1/models"
```

To rotate the token, update `/etc/caddy/ollama.env` and restart Caddy.

## Serve HTTPS on port 80

Clients that require port 80 can reach the same TLS listener through a firewall
redirect. Keep Caddy on port 443 and redirect port 80 to it, for example with
an idempotent `ExecStartPre` script in the systemd override:

```sh
iptables -t nat -A PREROUTING -p tcp --dport 80 -j REDIRECT --to-ports 443
```

Then `https://inference.example.com:80/v1` uses the same certificate and
bearer-token checks as port 443.

## Connect OpenCode

Put this in the laptop project's `opencode.jsonc` and ensure `OLLAMA_API_KEY`
is exported in the environment that starts OpenCode:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "providers": {
    "ollama": {
      "settings": {
        "baseURL": "https://inference.example.com/v1",
        "apiKey": "{env:OLLAMA_API_KEY}"
      }
    }
  }
}
```

Keep the token private. OpenCode may send repository content through this
endpoint, and Caddy should be updated if streaming, timeouts or request size
limits change. For shared access, prefer a single-user SSH tunnel or add an
authenticated gateway with per-user credentials and rate limits.
