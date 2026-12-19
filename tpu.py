#!/usr/bin/env python3
"""Build and administer one GCP TPU stack from the local checkout."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from tpu_gateway.worker import profiles, validate_profile

ROOT = Path(__file__).resolve().parent
TF = ROOT / "infrastructure/gcp-tpu"
CONFIG = TF / "mac.auto.tfvars.json"
PRIVATE = ROOT / ".deployment/gcp-tpu"
TOKEN = PRIVATE / "client.token"


def run(*args: str, capture: bool = False, data: bytes | None = None) -> str:
    result = subprocess.run(args, cwd=ROOT, check=True, input=data,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout.decode().strip() if capture else ""


def tf(*args: str, capture: bool = False) -> str:
    return run("terraform", f"-chdir={TF}", *args, capture=capture)


def outputs() -> dict:
    return {key: obj["value"] for key, obj in json.loads(tf("output", "-json", capture=True)).items()}


def save(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        f.write(text)
    os.replace(f.name, path)


def credentials(cfg: dict, out: dict) -> None:
    scope = ["--project", cfg["project_id"]]
    secret = out["secret_id"]
    versions = run("gcloud", "secrets", "versions", "list", secret, *scope,
                   "--format=value(name)", "--limit=1", capture=True)
    if not versions:
        run("gcloud", "secrets", "versions", "add", secret, *scope, "--data-file=-",
            data=secrets.token_urlsafe(48).encode())
    value = run("gcloud", "secrets", "versions", "access", "latest", *scope,
                "--secret", secret, capture=True)
    if not value:
        raise SystemExit("No gateway credential")
    save(TOKEN, value)


def api(url: str, path: str, data: dict | None = None) -> dict:
    req = Request(url + path, data=json.dumps(data).encode() if data is not None else None,
                  headers={"Authorization": "Bearer " + TOKEN.read_text().strip(),
                           "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=120) as res:
            return json.load(res)
    except HTTPError as exc:
        if exc.code == 403 and path in ("/warm", "/v1/chat/completions"):
            from tpu_gateway.state import HOURS
            raise SystemExit(f"TPU unavailable. Serving hours are {HOURS} daily.") from None
        raise SystemExit(f"{path} returned HTTP {exc.code}. Check Cloud Run logs and /status.") from None


def stop(url: str) -> None:
    result = api(url, "/stop", {})
    for _ in range(150):
        if result["state"] in ("stopped", "failed") and result["paused"]:
            print("Paused. No TPU worker.")
            return
        time.sleep(8)
        result = api(url, "/status")
    raise SystemExit("Stop pending. Verify the TPU and queued resource before cleanup.")


def warm(url: str, wait: bool) -> None:
    result = api(url, "/warm", {})
    deadline = time.monotonic() + 1380
    while True:
        print(result, flush=True)
        if not wait or result["state"] == "ready":
            return
        if result["state"] != "starting" or time.monotonic() >= deadline:
            raise SystemExit("TPU not ready. Check status and Cloud Run logs.")
        time.sleep(15)
        result = api(url, "/status")


def publish(registry: str) -> str:
    image = f"{registry}/gateway:{secrets.token_hex(8)}"
    run("docker", "buildx", "build", "--platform", "linux/amd64", "--load",
        "--provenance=false", "-t", image, "tpu_gateway")
    with tempfile.TemporaryDirectory() as folder:
        token = run("gcloud", "auth", "print-access-token", capture=True)
        run("docker", "--config", folder, "login", "-u", "oauth2accesstoken", "--password-stdin",
            registry.split("/")[0], data=token.encode())
        run("docker", "--config", folder, "push", image)
    return image


def overlay(url: str, model: str) -> None:
    limit = profiles()[model]["max_model_len"]
    config = {
        "$schema": "https://opencode.ai/config.json",
        "model": f"gcp-tpu/{model}", "default_agent": "gcp-tpu",
        "provider": {"gcp-tpu": {
            "npm": "@ai-sdk/openai-compatible", "name": "Google Cloud TPU",
            "options": {"baseURL": url + "/v1", "apiKey": "{file:./client.token}"},
            "models": {model: {"name": model, "limit": {"context": limit, "output": limit // 4}}}
        }},
        "agent": {"gcp-tpu": {"mode": "primary", "model": f"gcp-tpu/{model}",
                              "prompt": "Answer concisely. You have no tools.",
                              "permission": {"*": "deny"}}}
    }
    save(PRIVATE / "opencode.json", json.dumps(config, indent=2) + "\n")


def ask(model: str, question: str) -> None:
    """Run a short, isolated OpenCode conversation against the deployed profile."""
    with tempfile.TemporaryDirectory() as folder:
        env = os.environ.copy()
        instructions = Path(env.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "opencode/AGENTS.md"
        if instructions.is_file():
            config = Path(folder) / "opencode"
            config.mkdir()
            (config / "AGENTS.md").symlink_to(instructions.resolve())
        env.update(XDG_CONFIG_HOME=folder, OPENCODE_CONFIG=str(PRIVATE / "opencode.json"))
        subprocess.run(["opencode", "run", "--standalone", "--agent", "gcp-tpu",
                        "--model", f"gcp-tpu/{model}", "--title", "TPU question", "--", question],
                       cwd=folder, env=env, stdin=subprocess.DEVNULL, check=True)


def check_state(cfg: dict, out: dict) -> None:
    if out.get("name", cfg["name"]) != cfg["name"] or (
        out.get("bucket") and out["bucket"] != f"{cfg['project_id']}-{cfg['name']}-models"
    ):
        raise SystemExit("Terraform state does not match the local stack settings.")


def configure(args: argparse.Namespace) -> dict:
    cfg = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
    for key in ("project_id", "name"):
        value = getattr(args, key)
        if value and key in cfg and cfg[key] != value:
            raise SystemExit("Project and stack are fixed for this Terraform state.")
    if not cfg:
        if not args.project_id:
            raise SystemExit("Pass --project PROJECT_ID for the first deployment")
        cfg = {"project_id": args.project_id, "name": args.name or "runner-tpu",
               "model": "qwen3-coder-30b", "provisioning": "flex"}
    cfg.pop("idle_minutes", None)
    for key in ("model", "provisioning", "scheduled", "max_minutes"):
        if getattr(args, key) is not None:
            cfg[key] = getattr(args, key)
    validate_profile(cfg["model"], profiles()[cfg["model"]])
    if not 1 <= cfg.get("max_minutes", 1140) <= 10080:
        raise SystemExit("Require 1 <= max minutes <= 10080")
    return cfg


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "deploy", "status", "warm", "stop", "smoke",
                                           "models", "destroy", "refresh", "ask"])
    parser.add_argument("question", nargs="?")
    parser.add_argument("--project", dest="project_id")
    parser.add_argument("--name")
    parser.add_argument("--model", choices=profiles().keys())
    parser.add_argument("--provisioning", choices=["flex", "on-demand"])
    parser.add_argument("--scheduled", action=argparse.BooleanOptionalAction,
                        help="keep a dedicated TPU throughout serving hours, including idle time")
    parser.add_argument("--max-minutes", type=int)
    parser.add_argument("--confirm", help="project/stack name required for permanent destruction")
    parser.add_argument("--wait", action="store_true", help="poll /status after warm")
    args = parser.parse_args()
    if (args.action == "ask") != bool(args.question):
        parser.error('Only ask takes a question. Use tpu.py ask "your question"')
    if args.action == "models":
        for key, value in profiles().items():
            print(key, value["repo"], value["max_model_len"])
        return
    PRIVATE.mkdir(parents=True, exist_ok=True)
    if args.action in ("plan", "deploy"):
        cfg = configure(args)
        tf("init", "-input=false")
        if args.action == "plan":
            with tempfile.NamedTemporaryFile(suffix=".tfvars.json", mode="w") as f:
                json.dump(cfg, f)
                f.flush()
                tf("plan", "-input=false", "-var-file=" + f.name)
            return
        out = outputs()
        check_state(cfg, out)
        if out.get("url") and not cfg.get("image"):
            raise SystemExit("Restore mac.auto.tfvars.json for the existing stack first.")
        if not cfg.get("image"):
            save(CONFIG, json.dumps(cfg, indent=2))
            tf("apply", "-input=false", "-auto-approve")
            out = outputs()
        credentials(cfg, out)
        cfg["image"] = publish(out["registry"])
        save(CONFIG, json.dumps(cfg, indent=2))
        tf("apply", "-input=false", "-auto-approve")
        out = outputs()
        overlay(out["url"], cfg["model"])
        print(out["url"] + "/v1")
        print(api(out["url"], "/v1/models"))
        return
    if not CONFIG.exists():
        raise SystemExit("No local stack settings. Deploy or restore mac.auto.tfvars.json first.")
    cfg = json.loads(CONFIG.read_text())
    out = outputs()
    check_state(cfg, out)
    url = out.get("url")
    if args.action == "destroy":
        if args.confirm != cfg["project_id"] + "/" + cfg["name"]:
            raise SystemExit("Supply --confirm PROJECT_ID/STACK to purge cached models and destroy.")
        if url:
            credentials(cfg, out)
            stop(url)
        if out.get("bucket"):
            bucket = "gs://" + out["bucket"]
            if run("gcloud", "storage", "ls", bucket, capture=True):
                run("gcloud", "storage", "rm", "--recursive", bucket + "/**")
        tf("destroy", "-input=false", "-auto-approve")
        for path in (TOKEN, PRIVATE / "opencode.json", CONFIG):
            path.unlink(missing_ok=True)
        return
    if not url:
        raise SystemExit("Complete deployment first.")
    if args.action == "refresh":
        credentials(cfg, out)
        overlay(url, cfg["model"])
    if args.action == "ask":
        if api(url, "/status")["state"] != "ready":
            raise SystemExit("Worker not ready. Check status or run python3 tpu.py warm --wait.")
        ask(cfg["model"], args.question)
    elif args.action == "stop":
        stop(url)
    elif args.action == "warm":
        warm(url, args.wait)
    elif args.action == "smoke":
        print(api(url, "/v1/chat/completions",
                  {"model": cfg["model"], "messages": [{"role": "user", "content": "What is 6 times 7?"}],
                   "max_tokens": 64, "temperature": 0}))
    else:
        print(url + "/v1")
        print(api(url, "/status"))


if __name__ == "__main__":
    main()
