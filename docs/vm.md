# Run inference on a Linux VM

For new dedicated VMs use the [automated deployment guide](deployment.md).
The manual steps below apply to existing hosts.

## Prepare the host

Use a CPU-only Ubuntu VM (up to 12 vCPUs and 200 GB RAM) with enough memory for the model and its context, persistent
disk space for Docker images and weights, and outbound HTTPS for downloads.
A private VM may need NAT. Install [Docker Engine and the Compose plugin](https://docs.docker.com/engine/install/ubuntu/)
using Engine 28+ for [loopback isolation](https://docs.docker.com/engine/network/port-publishing/). Install GNU Make and Python 3.10+. Check that your account can run `docker info`
and that `docker compose version` reports 2.30 or later.

On Compute Engine, configure [IAP TCP forwarding](https://docs.cloud.google.com/iap/docs/using-tcp-forwarding)
and grant the operator IAP tunnel and SSH access. Allow TCP 22 from
`35.235.240.0/20` to this VM. Keep the inference port closed to inbound
traffic. [Local Ollama requests need no authentication](https://docs.ollama.com/api/authentication),
so use a trusted host.

## Start and verify

Copy or clone this repository onto the VM. From its root, optionally set
`MODEL` and `PORT` in `.env`. Start the CPU service and test a completion.

```sh
make up
make smoke
```

After the small model passes, follow the [OpenCode guide](opencode.md)
to switch to the larger profile on a suitable VM. For smaller hosts, choose
a model and quotas using the [system guide](system.md).

## Connect from your workstation

For direct HTTPS access via the external IP, follow the
[Nginx gateway guide](nginx.md). For SSH forwarding, use the steps below.

With the Google Cloud CLI authenticated, replace the uppercase placeholders
and leave this [SSH tunnel](https://docs.cloud.google.com/sdk/gcloud/reference/compute/ssh) running.

```sh
gcloud compute ssh VM_NAME --project=PROJECT_ID --zone=ZONE --tunnel-through-iap \
  -- -N -o ExitOnForwardFailure=yes -L 127.0.0.1:11434:127.0.0.1:11434
```

On [AWS EC2](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/connect-linux-inst-ssh.html)
or [Azure VMs](https://learn.microsoft.com/en-us/azure/virtual-machines/linux-vm-connect),
use an SSH-reachable private address or a trusted bastion. Restrict SSH
to your management network in the security group or network security group.
With your SSH key configured, use `ssh -N -L 127.0.0.1:11434:127.0.0.1:11434 USER@HOST`.
If port 11434 is busy locally, change the first port to 11435 and update the client URL.
If you changed the VM port, replace the last `11434`. In another terminal,
run `curl -fsS http://127.0.0.1:11434/api/tags` to list the installed models.

## Shut down

Close the tunnel with Ctrl+C. Run `make down` on the VM to stop the service
and retain cached models. Stop the VM separately when idle. Review any
remaining disk and reserved resource charges.
