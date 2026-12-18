"""Install a pinned, CPU-only llama.cpp endpoint for short OpenCode requests."""
import argparse
import hashlib
import json
import os
import platform
import plistlib
import secrets
import subprocess
import tempfile
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path

LABEL = "local.model-runner.quick"
HOME = Path.home() / "Library" / "Application Support" / LABEL
PLIST = Path.home() / "Library" / "LaunchAgents" / (LABEL + ".plist")
BUILD = "b13465"
SERVER = HOME / ("llama-" + BUILD) / "llama-server"
TOKEN = HOME / "client.token"
MODEL = HOME / "model.gguf"
PORT = 8082
ASSETS = (
    (HOME / "runtime.tgz",
     f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/llama-{BUILD}-bin-macos-arm64.tar.gz",
     "153ad8f20da592150e7d60d4ae3cd27772800784165ece7c70139c3001578613"),
    (MODEL, "https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/resolve/"
     "ebb2015119c907b064c512bf053e945850b5875f/qwen2.5-coder-0.5b-instruct-q4_0.gguf",
     "9739055e046d62a937e5b7879012209ef40ebea8a1569a96028de491f3f091d5"),
)


def checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def install() -> None:
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path, url, expected in ASSETS:
        if path.exists() and checksum(path) == expected:
            continue
        with tempfile.TemporaryDirectory(dir=HOME) as tmp:
            part = Path(tmp) / "download"
            subprocess.run(["curl", "-qfsSL", "--proto", "=https", "--retry", "2",
                            "-o", str(part), url], check=True)
            if checksum(part) != expected:
                raise SystemExit(f"Checksum mismatch for {path.name}")
            part.replace(path)
    subprocess.run(["tar", "-xzf", "runtime.tgz", "--include=*/llama-server",
                    "--include=*/*.dylib"], cwd=HOME, check=True)
    if not TOKEN.exists():
        with TOKEN.open("x") as token:
            token.write(secrets.token_hex(32))


def ready() -> bool:
    conn = HTTPConnection("127.0.0.1", PORT, timeout=1)
    try:
        key = TOKEN.read_text().strip()
        conn.request("GET", "/v1/models", headers={"Authorization": "Bearer " + key})
        response = conn.getresponse()
        return response.status == 200 and any(
            m["id"] == "qwen-fast" for m in json.load(response)["data"])
    except (OSError, ValueError, HTTPException, KeyError):
        return False
    finally:
        conn.close()


def command() -> list[str]:
    return [str(SERVER), "-m", str(MODEL), "--device", "none", "-ngl", "0",
            "--no-op-offload", "--no-mmproj", "--no-ui", "--jinja",
            "--host", "127.0.0.1", "--port", str(PORT), "--api-key-file", str(TOKEN),
            "--alias", "qwen-fast", "-t", "6", "-tb", "8", "-c", "8192",
            "-np", "1", "--cache-ram", "32"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "status"))
    action = parser.parse_args().action
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        parser.error("requires Apple Silicon macOS")
    os.umask(0o077)
    domain = f"gui/{os.getuid()}"
    if action == "status":
        print("ready" if ready() else "unavailable")
        return
    if action == "start" and ready():
        print("ready")
        return
    if PLIST.exists():
        if plistlib.loads(PLIST.read_bytes()).get("Label") != LABEL:
            parser.error("unexpected launch agent file")
        subprocess.run(["launchctl", "bootout", domain + "/" + LABEL],
                       stderr=subprocess.DEVNULL, check=False)
        PLIST.unlink()
    if action == "stop":
        return
    install()
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps(dict(Label=LABEL, ProgramArguments=command(),
                                          RunAtLoad=True, KeepAlive={"SuccessfulExit": False})))
    subprocess.run(["launchctl", "bootstrap", domain, str(PLIST)], check=True)
    for _ in range(120):
        if ready():
            print("Ready on 127.0.0.1:8082")
            return
        time.sleep(0.4)
    subprocess.run(["launchctl", "bootout", domain + "/" + LABEL], check=False)
    PLIST.unlink()
    raise SystemExit("Local runner failed to start. Check port 8082 and login item permissions.")


if __name__ == "__main__":
    main()
