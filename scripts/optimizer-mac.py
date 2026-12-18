"""Start or stop the workspace proxy in the current user's macOS login session."""
import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from urllib.error import URLError

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".deployment" / "optimizer"
LABEL = "local.model-runner.optimizer." + hashlib.sha256(str(ROOT).encode()).hexdigest()[:10]
DOMAIN = f"gui/{os.getuid()}"
PLIST = Path.home() / "Library" / "LaunchAgents" / (LABEL + ".plist")
RUNTIME = Path.home() / "Library" / "Application Support" / LABEL


def ready() -> bool:
    try:
        secret = (STATE / "client.token").read_text().strip()
        request = urllib.request.Request("http://127.0.0.1:8787/v1/models",
                                         headers={"Authorization": "Bearer " + secret})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=1) as response:
            return response.status == 200
    except (OSError, URLError):
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "status"))
    parser.add_argument("--cloud")
    parser.add_argument("--mlx", action="store_true")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("macOS only. Run optimizer.py directly on other systems.")
    if args.action == "status":
        print("ready" if ready() else "unavailable")
        return
    if args.action == "start" and not args.cloud:
        parser.error("start requires --cloud https://HOST:8443")
    os.umask(0o077)
    if PLIST.exists():
        if plistlib.loads(PLIST.read_bytes()).get("Label") != LABEL:
            parser.error("unexpected launch agent file")
        subprocess.run(["launchctl", "bootout", DOMAIN + "/" + LABEL], check=False,
                       stderr=subprocess.DEVNULL)
        PLIST.unlink()
    if args.action == "stop":
        (RUNTIME / "nginx/private/client.token").unlink(missing_ok=True)
        return
    if ready():
        parser.error("another proxy is already running")
    STATE.mkdir(parents=True, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    # Login agents cannot reliably read workspaces under Downloads.
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    secret = STATE / "client.token"
    if not secret.exists():
        with secret.open("x") as out:
            out.write(secrets.token_hex(32))
    for name in ("optimizer.py", "context_policy.py", "nginx/private/client.token",
                 ".deployment/optimizer/client.token"):
        target = RUNTIME / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
        target.chmod(0o600)
    program = [sys.executable, "-B", str(RUNTIME / "optimizer.py"), "--cloud", args.cloud]
    if args.mlx:
        program.append("--mlx")
    PLIST.write_bytes(plistlib.dumps(dict(Label=LABEL, ProgramArguments=program,
        RunAtLoad=True, KeepAlive={"SuccessfulExit": False},
        StandardErrorPath=str(RUNTIME / "proxy.log"))))
    subprocess.run(["launchctl", "bootstrap", DOMAIN, str(PLIST)], check=True)
    for _ in range(80):
        if ready():
            print("Workspace proxy ready on http://127.0.0.1:8787/v1")
            return
        time.sleep(0.3)
    subprocess.run(["launchctl", "bootout", DOMAIN + "/" + LABEL], check=False)
    PLIST.unlink()
    sys.exit(f"Proxy failed to start. Check {RUNTIME / 'proxy.log'}")


if __name__ == "__main__":
    main()
