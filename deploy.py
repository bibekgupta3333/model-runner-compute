"""Control one dedicated model runner per Terraform working directory."""
import ipaddress
import json
import os
from pathlib import Path
import shlex
import subprocess as sp
import sys
import tarfile
import time

ENV = os.environ
AWS_TYPE = "r8i.2xlarge"
GCP_TYPE = "n4-custom-12-256000-ext"
REGIONS = {"aws": "us-east-2", "gcp": "us-central1", "azure": "eastus"}
FILES = ["scripts/bootstrap.sh", "scripts/release.sh", "scripts/idle.py", "client.py",
         "benchmark.py", "cost_report.py", "compose.yaml", "compose.sglang.yaml",
         "compose.colibri.yaml", "colibri/Dockerfile", "compose.nginx.yaml",
         "nginx/nginx.conf", "nginx/init.sh"]


def select(model: str, engine: str = "auto") -> tuple[str, str]:
    registry = json.loads(Path("registry.json").read_text())
    if model not in registry:
        raise ValueError(f"Unknown model. Choose from {list(registry)}")
    entry = registry[model]
    if engine == "auto":
        engine = entry["default"]
    if engine not in entry["engines"]:
        raise ValueError(f"Incompatible engine {engine} for {model}")
    return engine, entry["engines"][engine]


def variables(cloud: str, previous: dict) -> dict:
    values = {"region": REGIONS[cloud], "gateway": False, **previous}
    extra = {"aws": ["ZONE", "SPOT", "PUBLIC_GATEWAY"], "gcp": ["ZONE", "PROJECT_ID"], "azure": []}
    for key in ["REGION", "NAME", "INSTANCE_TYPE", "CLIENT_CIDR", "DISK_GB",
                "GATEWAY", *extra[cloud]]:
        if key not in ENV:
            continue
        value = ENV[key]
        if key in ("GATEWAY", "SPOT", "PUBLIC_GATEWAY"):
            if value not in ("true", "false"):
                raise ValueError(f"{key} must be true or false")
            value = value == "true"
        if key == "DISK_GB":
            value = int(value)
        values[key.lower()] = value
    if cloud == "aws" and values.setdefault("instance_type", AWS_TYPE) != AWS_TYPE:
        raise ValueError(f"AWS requires INSTANCE_TYPE={AWS_TYPE} (8 vCPUs, 64 GiB RAM)")
    if cloud != "aws" and ENV.get("SPOT") == "true":
        raise ValueError("SPOT is AWS-only")
    if cloud == "gcp" and not values.get("project_id"):
        raise ValueError("Set PROJECT_ID")
    if cloud == "gcp":
        if values.setdefault("instance_type", GCP_TYPE) != GCP_TYPE:
            raise ValueError(f"GCP requires INSTANCE_TYPE={GCP_TYPE}")
        if values.setdefault("disk_gb", 500) != 500:
            raise ValueError("GCP requires DISK_GB=500")
    if not values.get("client_cidr", "").endswith("/32") or ipaddress.IPv4Network(values["client_cidr"]).prefixlen != 32:
        raise ValueError("Set CLIENT_CIDR to your public IPv4/32")
    key = Path(ENV["SSH_KEY"]).expanduser()
    if not key.is_file():
        raise ValueError("Missing SSH_KEY")
    values["ssh_public_key"] = Path(str(key) + ".pub").read_text().strip()
    return values


def upload(ssh: list, args: list) -> None:
    # An explicit list excludes local credentials, tfstate, Git history and model files.
    command = ("set -e; sudo cloud-init status --wait; "
               "sudo install -d -m 700 /opt/model-runner; "
               "sudo tar --no-same-owner -xf - -C /opt/model-runner; "
               "sudo bash -c " + shlex.quote("cd /opt/model-runner && bash scripts/release.sh " + shlex.join(args)))
    with sp.Popen([*ssh, command], stdin=sp.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdin, mode="w|") as bundle:
            for file in FILES:
                bundle.add(file, recursive=False)
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("Release failed. VM remains provisioned for retry or destroy.")


def power(cloud: str, action: str, config: dict, outputs: dict) -> list:
    vm = outputs["instance_id"]
    if cloud == "aws":
        if outputs["spot"]:
            raise ValueError("One-time Spot instances cannot stop/start. Use destroy.")
        return ["aws", "ec2", action + "-instances", "--instance-ids", vm, "--region", outputs["region"]]
    if cloud == "gcp":
        return ["gcloud", "compute", "instances", action, vm, "--zone", outputs["zone"],
                "--project", config["project_id"], "--quiet"]
    return ["az", "vm", "deallocate" if action == "stop" else "start", "-g",
            outputs["resource_group"], "-n", vm, "--subscription", ENV["ARM_SUBSCRIPTION_ID"]]


def main(action: str) -> None:
    cloud = ENV.get("CLOUD", "")
    if cloud not in REGIONS:
        raise ValueError("Set CLOUD=aws, gcp or azure")
    directory = Path("infrastructure") / cloud
    tf = ["terraform", "-chdir=" + str(directory)]
    path = directory / "deployment.auto.tfvars.json"
    config = json.loads(path.read_text()) if path.exists() else {}
    direct = action == "release" and bool(ENV.get("KNOWN_HOSTS"))
    idle = ENV.get("IDLE_MINUTES", "keep")
    if idle != "keep" and (not idle.isdecimal() or int(idle) > 10080):
        raise ValueError("Use IDLE_MINUTES=0..10080")
    if action in ("plan", "deploy", "release"):
        engine, model = select(ENV.get("MODEL", "qwen2.5:0.5b"), ENV.get("ENGINE", "auto"))
    if action in ("plan", "deploy"):
        proposed = variables(cloud, config)
        if (directory / "terraform.tfstate").exists() and config:
            for key in ("project_id", "region"):
                if proposed.get(key) != config.get(key):
                    raise ValueError("Use separate state for a different region or project")
        config = proposed
        if config.get("spot") and idle not in ("keep", "0"):
            raise ValueError("Do not power off one-time Spot instances")
        path.write_text(json.dumps(config, indent=2))
        sp.run([*tf, "init", "-input=false", "-lockfile=readonly"], check=True)
        if action == "plan":
            sp.run([*tf, "plan", "-input=false"], check=True)
            return
        flags = ["-auto-approve", "-input=false"] if ENV.get("APPROVE") == "yes" else []
        sp.run([*tf, "apply", *flags], check=True)
    if action == "destroy":
        if ENV.get("CONFIRM") != cloud:
            raise ValueError("Set CONFIRM equal to CLOUD to delete this stack and its disks")
        sp.run([*tf, "destroy", "-auto-approve", "-input=false"], check=True)
        path.unlink(missing_ok=True)
        return
    if direct:
        host = ENV["HOST"]
        known = Path(ENV["KNOWN_HOSTS"])
        policy = "yes"
    else:
        outputs = {k: v["value"] for k, v in json.loads(sp.check_output([*tf, "output", "-json"])).items()}
        if action in ("start", "stop"):
            sp.run(power(cloud, action, config, outputs), check=True)
            return
        host = outputs["public_ip"]
        known = directory / ".terraform" / "known_hosts"
        policy = "accept-new"
    ipaddress.IPv4Address(host)
    ssh = ["ssh", "-i", str(Path(ENV["SSH_KEY"]).expanduser()), "-o", "IdentitiesOnly=yes",
           "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "StrictHostKeyChecking=" + policy,
           "-o", "UserKnownHostsFile=" + str(known.resolve()), "ubuntu@" + host]
    if action in ("deploy", "release"):
        if config.get("spot") and idle not in ("keep", "0"):
            raise ValueError("Spot poweroff terminates the instance")
        for _ in range(36):
            if sp.run([*ssh, "true"]).returncode == 0:
                break
            time.sleep(5)
        else:
            raise RuntimeError("SSH unavailable. Check access and retry release or destroy.")
        if cloud == "aws":
            hardware = sp.check_output([*ssh, "cat /sys/class/dmi/id/product_name && nproc"], text=True)
            if hardware.split() != [AWS_TYPE, "8"]:
                raise ValueError(f"AWS releases require {AWS_TYPE} with 8 enabled vCPUs")
        if cloud == "gcp":
            machine = sp.check_output([*ssh, "curl -fsS --max-time 5 --noproxy '*' "
                                       "-H 'Metadata-Flavor: Google' "
                                       "http://metadata.google.internal/computeMetadata/v1/instance/machine-type"],
                                      text=True).strip().split("/")[-1]
            if machine != GCP_TYPE:
                raise ValueError(f"GCP releases require {GCP_TYPE}")
        gateway = "keep" if direct else str(config["gateway"]).lower()
        upload(ssh, [engine, model, host, gateway, idle])
        return
    commands = {
        "status": "docker ps; docker stats --no-stream; free -h; df -h /; "
                  "minutes=$(cat idle-minutes 2>/dev/null || echo 0); echo idle_minutes=$minutes; "
                  "python3 scripts/idle.py --minutes $((minutes > 0 ? minutes : 30)) --dry-run",
        "logs": 'docker compose -p "mrc-$engine" -f "$engine.yaml" logs --tail 60',
        "verify": 'python3 client.py --port "$port" --model "$model"',
    }
    if action == "benchmark":
        options = ["--cloud", cloud, "--region", config["region"]]
        if ENV.get("HOURLY_USD"):
            options.extend(["--hourly-usd", ENV["HOURLY_USD"]])
        commands[action] = 'python3 cost_report.py --port "$port" --model "$model" ' + shlex.join(options)
    script = "set -e; cd /opt/model-runner; set -a; source .env; set +a; read -r engine model port < active; "
    sp.run([*ssh, "sudo bash -c " + shlex.quote(script + commands[action])], check=True)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except (KeyError, ValueError, RuntimeError, OSError, sp.CalledProcessError) as exc:
        sys.exit(f"Deployment error: {exc}")
