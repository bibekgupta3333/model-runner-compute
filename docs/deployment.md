# Deploy a dedicated CPU runner

Use one Terraform working directory per provider and one active inference
engine per VM. This workflow creates billable resources. Keep existing
servers outside its state. For manual setup on an existing host see
[the VM guide](vm.md).

## Prerequisites

Use Terraform 1.6+, Python 3.10+, GNU Make, tar-compatible Ubuntu 24.04
hosts and an OpenSSH key pair. The controller uses the public key from
`$SSH_KEY.pub`. Provide a trusted public IPv4 address with a /32 prefix.
The VM needs outbound HTTPS, package repositories and access to image
and model registries. Set cloud credentials locally using the provider's
normal CLI or environment. They are never copied to the runner.

| CLOUD | Default region and VM | Requirements |
|---|---|---|
| aws | us-east-2, r8i.2xlarge | AWS CLI, EC2 permissions, default VPC with a public default subnet |
| gcp | us-central1, n4-custom-12-256000-ext | Application Default Credentials, PROJECT_ID, Compute API, metadata SSH keys enabled, N4 zone with Hyperdisk Balanced |
| azure | eastus, Standard_E8s_v6 | Azure CLI login, ARM_SUBSCRIPTION_ID, registered Microsoft.Network and Microsoft.Compute providers |

GCP and Azure create dedicated networks. AWS adds a dedicated security
group. All three allocate a stable public IP. Keep the generated local
Terraform state and `deployment.auto.tfvars.json` protected and backed up.
Use a separate checkout or configured backend per environment. Never
change the account, project or region of a live state file.

## Provision

Replace the example CIDR. Select one provider per deployment.

```sh
export SSH_KEY="$HOME/.ssh/id_rsa"
export CLIENT_CIDR=203.0.113.5/32
export CLOUD=aws
# For GCP use CLOUD=gcp and export PROJECT_ID and optionally ZONE.
# For Azure use CLOUD=azure and export ARM_SUBSCRIPTION_ID.
export MODEL=qwen2.5:0.5b
make plan
make deploy
make verify
make status
```

Review Terraform's plan before confirming. Use `APPROVE=yes` for an
already reviewed noninteractive deployment. Inputs include `NAME`, `REGION`,
`INSTANCE_TYPE`, `DISK_GB` (500 on GCP, default 200 elsewhere), `GATEWAY=true`, and `ZONE` on
AWS or GCP. Terraform inputs persist locally between plans. A plan writes
the selected variables even if you skip apply. Keep model selection in
your shell for subsequent releases.

AWS requires `r8i.2xlarge` (8 vCPUs, 64 GiB RAM) for tests and production.
If a saved configuration uses another size, set `INSTANCE_TYPE=r8i.2xlarge`
and review the plan before applying. Never fall back to another instance type.
Spot is opt-in with `SPOT=true`. A one-time Spot VM
terminates on interruption and loses the boot disk. Retry another zone
if capacity is unavailable. Destroy remaining resources even after a failed
deployment. For durable deployments, leave Spot disabled.

### Google Compute Engine N4

Use 12 vCPUs and 250 GiB (256,000 MiB) of
[extended memory](https://docs.cloud.google.com/compute/docs/instances/creating-instance-with-custom-machine-type).
For previously saved C4 settings, run the following with your SSH key,
client CIDR and project ID exported. Review any replacement or disk changes
before applying. Existing-host releases check the VM type through metadata.

```sh
make plan CLOUD=gcp INSTANCE_TYPE=n4-custom-12-256000-ext DISK_GB=500
```

The supplied monthly estimate includes $965.24 for compute, $40 for
500 GiB Hyperdisk Balanced, $15 for 6,000 IOPS and $30 for 890 MiB/s
provisioned throughput. That totals $1,050.24, about $1.44 per hour
over 730 hours. This estimate excludes variable charges such as logging,
monitoring and snapshots. No snapshot schedule is created.

Google's [Hyperdisk limits](https://docs.cloud.google.com/compute/docs/disks/hd-types/hyperdisk-balanced)
cap a 12-vCPU custom N4 at 480 MiB/s. Terraform retains the quoted 890 MiB/s
disk setting. At the quoted rate, provisioning 480 instead would save
about $16.40 per month. Use only compute costs for `HOURLY_USD`.
Run `terraform -chdir=infrastructure/gcp test` with Terraform 1.7+ for
mocked plan checks.

## Select a runner

The controller reads [registry.json](../registry.json) before provisioning.
It selects the engine once per release. Unsupported combinations fail
before Terraform runs. Use a default-sized VM for the larger models.

| MODEL | Default engine | API prefix with gateway enabled |
|---|---|---|
| qwen2.5:0.5b | Ollama | /ollama/v1 |
| qwen3-coder-30b | Colibri | /colibri/v1 |
| qwen3-coder:30b | Ollama | /ollama/v1 |
| Qwen/Qwen2.5-Coder-1.5B-Instruct | SGLang, requires AMX BF16 | /sglang/v1 |

```sh
make release MODEL=qwen3-coder-30b
make release MODEL=qwen3-coder-30b ENGINE=ollama
make logs
```

A release uploads only listed files to `/opt/model-runner` after cloud-init
finishes. First SSH contact uses accept-new and stores the key in the
provider's .terraform directory. Verify it against the cloud console.
The script installs Docker, starts the selected Compose project and
requests a completion. Engine changes interrupt service. To recover, rerun
`make release` with the last working selection. The Colibri download is
verified against a fixed SHA-256. Review model licenses before use.

Runner ports stay private. Use SSH forwarding or opt into the
[HTTPS gateway](nginx.md) during deployment. AWS accepts
`GATEWAY=true PUBLIC_GATEWAY=true` for all IPv4 clients on TCP 8443.
SSH remains restricted to `CLIENT_CIDR`. This setting persists in the
local deployment variables. Set `PUBLIC_GATEWAY=false` and apply again to
restrict HTTPS to the workstation. For managed hosts, use
`sudo cat /opt/model-runner/nginx/private/tls.crt` and
`sudo cat /opt/model-runner/nginx/private/token` as the remote SSH commands
in the gateway guide. Redirect output to protected local files. Only the
active backend will respond. Rotate the certificate before expiry.

## Operations

- `make status` shows container health, CPU, memory, disk and a dry-run idle check.
- `make release IDLE_MINUTES=60` installs a systemd timer on a dedicated
  non-Spot VM. Use `IDLE_MINUTES=0` to disable it. Omission retains the
  previous setting. Inspect `journalctl -u model-runner-idle.service`.
- The timer checks runner traffic, connections and health every minute.
  It rechecks before guest poweroff. It cannot detect unrelated work.
  [Azure guest shutdown can still incur charges](https://learn.microsoft.com/en-us/azure/virtual-machines/states-billing).
  Use `make stop` to deallocate an Azure VM.
- `make stop` and `make start` request the provider lifecycle operation
  using its CLI. Boot disks survive stop/start. Allow time before verifying.
  Stopped resources can retain disk and IP charges.
- `make destroy CONFIRM="$CLOUD"` deletes the managed stack, including
  caches. Back up required files first. Check the provider inventory.

## CI and releases

GitHub Actions validates changes on pull requests and pushes to main.
Manual dispatch on main releases application files to an existing VM
after tests. Configure protected environments named production-aws,
production-gcp and production-azure with reviewers and main-only branches.
Set DEPLOY_HOST (IPv4), DEPLOY_SSH_KEY and SSH_KNOWN_HOSTS (verified host
key line). Set the repository variable `RELEASE_RUNNER` to a runner label
with a fixed, allowlisted egress IP. The default hosted runner usually
cannot reach a workstation-only /32. Keep untrusted pull request jobs on
GitHub-hosted runners.
The release job does not provision cloud infrastructure or change ingress.

## Benchmark

Run on each deployment with the same model, CPU limits and context. Use
a current USD hourly compute price for its region and purchase option.
Omit HOURLY_USD for a timing-only result. Append records locally.

```sh
mkdir -p .deployment
make benchmark HOURLY_USD=0.0281 >> .deployment/results.jsonl
python3 cost_report.py --compare .deployment/results.jsonl
```

The first request warms caches. Warm throughput divides combined reported
output tokens by elapsed seconds for requests two and three. The estimate
assumes continuous serial load and excludes storage, IP, transfer, idle
time and CPU credit surcharges. Repeated short prompts favor cache hits.

## Validation

The [historical AWS sample](benchmarks/aws-t3-large.jsonl) predates the
r8i.2xlarge requirement. The earlier test on a two-vCPU
t3.large Spot host in us-east-2a with 40 GiB gp3 and Qwen2.5 0.5B yielded
14.416 warm tokens/s. At the observed Spot rate of USD 0.0281/hour,
that projects to USD 0.54 per million output tokens. This short test
does not measure sustained throughput or actual billed cost.

AWS provisioning, a no-change second plan, authenticated external HTTPS,
release-only SSH deployment, inference, status, idle dry-run, benchmark
and teardown passed. Terraform validation passed for all providers.
GCP and Azure live deployments, billable idle shutdown, on-demand power
cycling and GitHub-hosted execution remain unverified.
