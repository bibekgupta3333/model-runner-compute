"""Render Cloud TPU VM startup metadata from the model registry."""
import base64
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def profiles() -> dict:
    return json.loads((HERE.parent / "profiles.json").read_text())


def validate_profile(model: str, profile: dict) -> None:
    if not (re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", model)
            and re.fullmatch(r"[A-Za-z0-9_-][\w.-]*/[A-Za-z0-9_-][\w.-]*", profile["repo"])
            and re.fullmatch("[0-9a-f]{40}", profile["revision"])
            and profile["tensor_parallel_size"] == 4
            and 256 <= profile["max_model_len"] <= 32768):
        raise ValueError("Invalid v5litepod-4 model profile")
    files = profile["files"]
    if "config.json" not in files or not any(f.endswith(".safetensors") for f in files):
        raise ValueError("Expected a flat safetensors model")
    for name, (size, digest) in files.items():
        if not (re.fullmatch(r"[\w-][\w.-]*\.(json|txt|jinja|safetensors|model)", name)
                and size >= 0 and re.fullmatch("[0-9a-f]{40}([0-9a-f]{24})?", digest)):
            raise ValueError("Invalid weight file")
    if sum(size for size, _ in files.values()) > 39 * 1024**3:
        raise ValueError("Weights exceed worker tmpfs budget")


def startup_script(model: str, bucket: str, token: str, max_minutes: int = 120,
                   cache_key: str = "") -> str:
    if not (re.fullmatch("[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket)
            and re.fullmatch("[A-Za-z0-9_-]{32,128}", token)
            and (not cache_key or re.fullmatch("[A-Za-z0-9_-]{32,128}", cache_key))
            and type(max_minutes) is int and 1 <= max_minutes <= 10080):
        raise ValueError("Invalid TPU startup parameters")
    profile = profiles().get(model)
    if not profile:
        raise ValueError("Unknown TPU model")
    validate_profile(model, profile)
    config = dict(profile, model=model, bucket=bucket, token=token, cache_key=cache_key)
    payload = base64.b64encode(json.dumps(config).encode()).decode()
    # Write the service outside the metadata runner and return immediately.
    # systemd-run defers shutdown scheduling to avoid disabling SSH at boot.
    script = f"""#!/bin/bash
set -euo pipefail
umask 077
systemd-run --unit=model-deadline --on-active={max_minutes}m /usr/bin/systemctl poweroff
mkdir -p /models
mount -t tmpfs -o size=40G,mode=0700 tmpfs /models
cat >/run/model-worker.py <<'WORKER_EOF'
{(HERE / 'runtime.py').read_text()}
WORKER_EOF
echo '{payload}' | base64 -d >/run/model-worker.json
systemd-run --unit=model-worker /usr/bin/python3 -u /run/model-worker.py
"""
    if len(script.encode()) >= 256 * 1024:
        raise ValueError("Startup metadata too large")
    return script
