"""Install or undo the workspace-only OpenCode overlay without copying any secrets."""
import argparse
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".deployment" / "optimizer"


def save(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        f.write(text)
    os.replace(f.name, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "restore"))
    parser.add_argument("--fast", action="store_true", help="also register the optional Mac CPU agent")
    parser.add_argument("--ec2-fast", type=IPv4Address, metavar="IP",
                        help="register the fast agent on your trusted EC2 gateway")
    args = parser.parse_args()
    path = ROOT / "opencode.json"
    backup = STATE / "previous.json"
    installed = STATE / "installed.json"
    if path.is_symlink() or (ROOT / "opencode.jsonc").exists():
        parser.error("use the overlay manually with OPENCODE_CONFIG")
    if args.action == "restore":
        if not installed.exists() or path.read_text() != installed.read_text():
            parser.error("no matching installation or settings changed since installation")
        if backup.read_text():
            save(path, backup.read_text())
        else:
            path.unlink()
        installed.unlink()
        backup.unlink()
        return
    if installed.exists() or backup.exists():
        parser.error("profile already installed or backup exists")
    if not (STATE / "client.token").is_file():
        parser.error("start the optimizer first")
    if subprocess.run(["git", "check-ignore", "-q", "opencode.json"], cwd=ROOT).returncode:
        parser.error("exclude /opencode.json in .git/info/exclude or use OPENCODE_CONFIG")
    original = path.read_text() if path.exists() else ""
    config = json.loads(original or "{}")
    overlay = json.loads((ROOT / "scripts/opencode-optimizer.json").read_text())
    overlay["provider"]["runner"]["options"]["apiKey"] = "{file:./.deployment/optimizer/client.token}"
    if args.fast:
        fast = json.loads((ROOT / "scripts/opencode-fast.json").read_text())
        for section in ("provider", "agent"):
            overlay[section].update(fast[section])
    if args.ec2_fast:
        if not (ROOT / "nginx/private/client.token").is_file():
            parser.error("missing gateway client token")
        model = "qwen2.5-coder-0.5b"
        overlay["provider"]["ec2-fast"] = {
            "name": "EC2 CPU", "npm": "@ai-sdk/openai-compatible",
            "options": {"baseURL": f"https://{args.ec2_fast}:8443/fast/v1",
                        "apiKey": "{file:./nginx/private/client.token}"},
            "models": {model: {"name": "Qwen2.5 Coder 0.5B (EC2)",
                               "limit": {"context": 8192, "output": 768}}},
        }
        fast = json.loads((ROOT / "scripts/opencode-fast.json").read_text())
        agent = fast["agent"]["runner-fast"]
        agent.update(model=f"ec2-fast/{model}", description="Short answers on EC2 without tools",
                     prompt=agent["prompt"].replace("a local coding assistant", "an EC2 coding assistant"))
        overlay["agent"]["runner-ec2-fast"] = agent
    for key in ("provider", "agent"):
        if config.get(key, {}).keys() & overlay[key].keys():
            parser.error(f"existing {key} would be overwritten")
        config.setdefault(key, {}).update(overlay[key])
    for key in ("model", "default_agent"):
        config[key] = overlay[key]
    text = json.dumps(config, indent=2) + "\n"
    save(backup, original)
    save(installed, text)
    save(path, text)


if __name__ == "__main__":
    main()
