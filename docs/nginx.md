# Serve inference through the VM external IPv4 address

The optional gateway uses Linux host networking and listens on TCP 8443.
It leaves ports 80 and 443 available for existing sites. Cloud public IPs
often map to private VM addresses, so Nginx listens on all IPv4 interfaces.
Restrict ingress before deploying. Keep 8000, 11434 and 30000 on loopback.

| OpenAI-compatible base URL | Runner |
|---|---|
| `https://IP:8443/v1` or `https://IP:8443/colibri/v1` | Colibri |
| `https://IP:8443/ollama/v1` | Ollama |
| `https://IP:8443/sglang/v1` | SGLang |
| `https://IP:8443/fast/v1` | [Optional EC2 fast runner](ec2-fast.md) on loopback port 8083 |

Only the models and chat/completions paths are forwarded. The shared
gateway key grants access to all configured runners. Streaming is unbuffered.
Each client IP gets four concurrent requests, two requests per second with
a burst of 12, a 2 MiB body limit and a 600-second upstream idle timeout.

## Configure the Linux host

Use a stable public IPv4 address and a dedicated checkout. Install Docker
Compose and OpenSSL 1.1.1 or later. Run the desired engines first.
For Colibri, export its existing COLI_API_KEY in the shell before initialization.
The gateway stores this backend credential separately from its client key.

```sh
IP=203.0.113.10  # replace with the VM public IPv4
sh nginx/init.sh "$IP"
docker compose -f compose.nginx.yaml run --rm nginx -t
docker compose -f compose.nginx.yaml up -d
```

Initialization creates a private directory with a random client token,
an Nginx authorization map, and a self-signed 90-day IP certificate.
Only run it once per directory. Never publish private keys or commit tokens.
For clients requiring public trust, supply a trusted certificate chain and
matching key at `nginx/private/tls.crt` and `nginx/private/tls.key`.

## Restrict ingress

By default, allow TCP 8443 only from trusted client CIDRs. To serve
authenticated HTTPS from any IPv4 address on AWS, deploy with
`GATEWAY=true PUBLIC_GATEWAY=true`. The Elastic IP stays associated
across stop/start. Keep SSH limited to the workstation's public egress
IP with /32. Check for broader rules and update the SSH CIDR if it changes.

- [AWS EC2](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/security-group-rules-reference.html) — add a custom TCP inbound rule on a security group scoped to this VM.
- [Google Compute Engine](https://docs.cloud.google.com/firewall/docs/using-firewalls) — create a VPC ingress allow rule targeting the VM's dedicated network tag.
- [Azure VM](https://learn.microsoft.com/en-us/azure/virtual-network/network-security-groups-overview) — allow the source CIDR and destination port in the applicable NIC and subnet NSGs.

## Verify from your workstation

Transfer only the public certificate and gateway client token through trusted
SSH. The example assumes a deployment in `~/model-runner-gateway`. Replace
the username and SSH identity as needed. Keep the client files local.

```sh
IP=203.0.113.10
umask 077
mkdir -p nginx/private
ssh ubuntu@"$IP" 'cat ~/model-runner-gateway/nginx/private/tls.crt' > nginx/private/server.crt
ssh ubuntu@"$IP" 'cat ~/model-runner-gateway/nginx/private/token' > nginx/private/client.token
printf 'Authorization: Bearer %s\n' "$(cat nginx/private/client.token)" |
  curl -fsS --cacert nginx/private/server.crt -H @- "https://$IP:8443/v1/models"
```

Expect 401 without a valid token. Verify certificates even when testing.
For OpenCode, trust the server certificate in the client runtime and use
the matching base URL, bearer key and model ID. Keep SSH available as a
fallback if the client cannot trust a private certificate.

## Publicly trusted AWS IP certificate

For an existing public AWS gateway, put `{"acme_http":true}` in the ignored
`infrastructure/aws/acme.auto.tfvars.json` and apply the AWS Terraform plan.
Keep this setting for renewals. With both gateway flags enabled, it opens
TCP 80 for Certbot's temporary HTTP-01 listener. Leave that port unused
between validations. Inference remains on HTTPS port 8443.

Copy `nginx/certbot-deploy.sh` to the VM and run these commands from its
directory. Set IP to the Elastic IP. The hook targets `/opt/model-runner`.

```sh
sudo snap install --classic certbot
sudo /snap/bin/certbot certonly --standalone --preferred-profile shortlived \
  --ip-address "$IP" --cert-name model-runner
hook=/etc/letsencrypt/renewal-hooks/deploy/model-runner
sudo install -m 755 certbot-deploy.sh "$hook"
sudo env RENEWED_LINEAGE=/etc/letsencrypt/live/model-runner "$hook"
sudo /snap/bin/certbot renew --cert-name model-runner --dry-run --run-deploy-hooks
systemctl list-timers snap.certbot.renew.timer
```

[Let's Encrypt IP certificates](https://letsencrypt.org/2026/03/11/shorter-certs-certbot)
last about six days. Keep the renewal timer active and check expiry after
VM downtime. On clients, omit `--cacert` from the verification command above
and use system trust. Keep the bearer token.

## Maintenance

Run `openssl x509 -in nginx/private/tls.crt -noout -enddate` on the VM.
Renew before expiry or after an IP change. For a full rotation, move the
private directory to a protected backup, rerun initialization with the
backend key, validate and recreate the gateway with `up -d --force-recreate`.
Refresh client files afterward. For a certificate-only renewal, replace
the certificate and key in place, test and reload Nginx.

```sh
docker compose -f compose.nginx.yaml exec nginx nginx -t &&
  docker compose -f compose.nginx.yaml exec nginx nginx -s reload
```

To withdraw access, remove the cloud ingress rule and run
`docker compose -f compose.nginx.yaml down`. Backends remain available locally.
Run `sh tests/nginx.sh` for isolated Docker tests using mock backends.
