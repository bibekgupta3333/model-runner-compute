"""Standalone TPU VM worker, embedded in node metadata. Standard library only."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
import hmac
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import threading
import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

IMAGE = "vllm/vllm-tpu@sha256:b8edb608d5dd233bd2ecc696b5b975b08b27f7a5cef1c8a185e7690cb995261e"
WEIGHTS = Path("/models")
CACHE = Path("/var/cache/model-jax")


def metadata(path: str) -> str:
    req = Request("http://metadata.google.internal/computeMetadata/v1/instance/" + path,
                  headers={"Metadata-Flavor": "Google"})
    with urlopen(req, timeout=5) as response:
        return response.read().decode().strip()


def storage(cfg: dict, key: str = "", body=None, size: int = 0, prefix: str = ""):
    """Use the attached identity. Never replace an existing cache object."""
    token = json.loads(metadata("service-accounts/default/token"))["access_token"]
    headers = {"Authorization": "Bearer " + token}
    url = "https://storage.googleapis.com"
    path = f"/storage/v1/b/{cfg['bucket']}/o"
    if body is not None:
        query = urlencode(dict(name=key, uploadType="media", ifGenerationMatch=0))
        url += "/upload" + path + "?" + query
        headers.update({"Content-Length": str(size), "Content-Type": "application/octet-stream"})
    elif prefix:
        url += path + "?" + urlencode(dict(prefix=prefix, maxResults=256, fields="items(name,size)"))
    else:
        url += path + "/" + quote(key, safe="") + "?alt=media"
    return urlopen(Request(url, headers=headers, data=body), timeout=180 if size else 25)


def verify(path: Path, size: int, digest: str) -> bool:
    if path.stat().st_size != size:
        return False
    # Small Hugging Face files have Git blob IDs. LFS objects have SHA-256.
    check = sha256() if len(digest) == 64 else sha1(f"blob {size}\0".encode())
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(4 << 20), b""):
            check.update(chunk)
    return hmac.compare_digest(check.hexdigest(), digest)


def stage(cfg: dict, name: str) -> None:
    size, digest = cfg["files"][name]
    target = WEIGHTS / name
    key = f"weights/{cfg['revision']}/{name}"
    try:
        with storage(cfg, key) as src, target.open("wb") as dest:
            while chunk := src.read(4 << 20):
                if dest.tell() + len(chunk) > size:
                    raise ValueError("Weight cache overflow")
                dest.write(chunk)
        if verify(target, size, digest):
            return
    except (OSError, ValueError, HTTPException):
        pass
    url = f"https://huggingface.co/{cfg['repo']}/resolve/{cfg['revision']}/{name}"
    # Redirect bodies can exceed tiny configs. Verify the final file exactly below.
    subprocess.run(["curl", "-fsSL", "--retry", "3", "--proto", "=https",
                    "--max-filesize", str(max(65536, size)), "-o", str(target), url], check=True)
    if not verify(target, size, digest):
        raise ValueError(f"Wrong checksum for {name}")
    threading.Thread(target=publish, args=(cfg, key, target), daemon=True).start()


def publish(cfg: dict, key: str, path: Path) -> None:
    try:
        with path.open("rb") as src, storage(cfg, key, src, path.stat().st_size):
            pass
    except (OSError, HTTPException):
        print("Weight cache upload skipped", path.name)


def signature(cfg: dict, key: str, data: bytes) -> bytes:
    mac = hmac.new(cfg["cache_key"].encode(), key.encode() + b"\0", "sha256")
    mac.update(data)
    return mac.digest()


def cache_loop(cfg: dict, ready: threading.Event) -> None:
    """Best effort only. Do not execute unauthenticated compilation artifacts."""
    identity = [IMAGE, cfg["revision"], cfg["tensor_parallel_size"], cfg["max_model_len"]]
    prefix = "jax/" + sha256(json.dumps(identity).encode()).hexdigest() + "/"
    known = set()
    try:
        with storage(cfg, prefix=prefix) as response:
            items = json.load(response).get("items", [])
        for item in items:
            key = item["name"]
            name = key.removeprefix(prefix)
            if (ready.is_set() or not re.fullmatch(r"[a-zA-Z0-9_.-]+-cache", name)
                    or not key.startswith(prefix) or int(item["size"]) > 64 << 20):
                continue
            with storage(cfg, key) as response:
                blob = response.read((64 << 20) + 1)
            if len(blob) != int(item["size"]) or not hmac.compare_digest(
                    blob[:32], signature(cfg, key, blob[32:])):
                continue
            partial = CACHE / (name + ".restore")
            partial.write_bytes(blob[32:])
            partial.replace(CACHE / name)
            known.add(name)
    except (OSError, ValueError, HTTPException):
        print("Compilation cache restore skipped")
    ready.wait()
    while True:
        for path in CACHE.glob("*-cache"):
            if path.name in known or path.is_symlink():
                continue
            key = prefix + path.name
            try:
                if path.stat().st_size > (64 << 20) - 32:
                    continue
                data = path.read_bytes()
                blob = signature(cfg, key, data) + data
                with storage(cfg, key, blob, len(blob)):
                    known.add(path.name)
            except HTTPError as error:
                if error.code == 412:
                    known.add(path.name)
            except (OSError, HTTPException):
                print("Compilation cache upload skipped")
        time.sleep(30)


class Relay(BaseHTTPRequestHandler):
    """Permit only the private gateway's authenticated OpenAI requests."""
    token: str
    port = 8000
    startup_status = 503

    def log_message(self, *args) -> None:
        return

    def do_GET(self) -> None:
        self.forward(("/health", "/v1/models"))

    def do_POST(self) -> None:
        self.forward(("/v1/chat/completions",))

    def forward(self, allowed: tuple[str, ...]) -> None:
        supplied = self.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(supplied, ("Bearer " + self.token).encode()):
            self.send_error(401)
            return
        if self.path not in allowed:
            self.send_error(404)
            return
        if self.startup_status != 200:
            self.send_error(self.startup_status)
            return
        length = self.headers.get("Content-Length", "0")
        if not re.fullmatch("[0-9]{1,8}", length) or "Transfer-Encoding" in self.headers:
            self.send_error(400)
            return
        if int(length) > 2 << 20:
            self.send_error(413)
            return
        self.connection.settimeout(60)
        upstream = HTTPConnection("127.0.0.1", self.port, timeout=600)
        started = False
        try:
            body = self.rfile.read(int(length)) if self.command == "POST" else None
            upstream.request(self.command, self.path, body, {"Content-Type": "application/json"})
            response = upstream.getresponse()
            self.send_response(response.status)
            self.send_header("Content-Type", response.getheader("Content-Type", "application/json"))
            self.send_header("Connection", "close")
            self.end_headers()
            started = True
            while block := response.read1(65536):
                self.wfile.write(block)
        except (OSError, HTTPException):
            if not started:
                self.send_error(500 if self.path == "/health" else 502)
        finally:
            upstream.close()


def warmup(model: str) -> None:
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        try:
            with urlopen("http://127.0.0.1:8000/health", timeout=3):
                break
        except OSError:
            running = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}",
                                      "model-vllm"], capture_output=True, text=True)
            if running.stdout.strip() != "true":
                raise RuntimeError("Model container exited during startup") from None
            time.sleep(3)
    else:
        raise TimeoutError("vLLM startup timed out")
    # Exercise the common short input sizes before the relay accepts traffic.
    # Qwen3-Coder tokenizes these as roughly 11, 21, 56, 101 and 151 tokens.
    for count in (0, 10, 45, 90, 140):
        text = "test " * count + "Reply OK."
        body = json.dumps(dict(model=model, messages=[dict(role="user", content=text)],
                               temperature=0, max_tokens=2)).encode()
        request = Request("http://127.0.0.1:8000/v1/chat/completions", body,
                          {"Content-Type": "application/json"})
        with urlopen(request, timeout=180) as response:
            if not json.load(response)["choices"]:
                raise RuntimeError("No warm-up result")


def start_model(cfg: dict) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    ready = threading.Event()
    if cfg.get("cache_key"):
        threading.Thread(target=cache_loop, args=(cfg, ready), daemon=True).start()
    with ThreadPoolExecutor(10) as pool:
        jobs = [pool.submit(stage, cfg, name) for name in cfg["files"]]
        for delay in (15, 5, 10, 15):
            time.sleep(delay)
            if subprocess.run(["docker", "pull", "-q", IMAGE]).returncode == 0:
                break
        else:
            raise RuntimeError("vLLM image unavailable")
        for job in jobs:
            job.result()
    ready.set()
    subprocess.run([
        "docker", "run", "-d", "--name", "model-vllm", "--privileged", "--network", "host",
        "--shm-size", "12g", "-v", f"{WEIGHTS}:/weights:ro", "-v", f"{CACHE}:/jax",
        "-e", "JAX_COMPILATION_CACHE_DIR=/jax", "--entrypoint", "vllm", IMAGE,
        "serve", "/weights", "--served-model-name", cfg["model"], "--host", "127.0.0.1",
        "--port", "8000", "--tensor-parallel-size", str(cfg["tensor_parallel_size"]),
        "--max-model-len", str(cfg["max_model_len"]), "--max-num-seqs", "1",
        "--max-num-batched-tokens", str(cfg["max_model_len"]), "--enforce-eager"
    ], check=True)
    warmup(cfg["model"])
    Relay.startup_status = 200
    print("TPU relay ready")


def supervise(cfg: dict) -> None:
    try:
        start_model(cfg)
    except Exception as exc:
        # Keep the authenticated health path alive so the controller can
        # retire an unsuccessful worker before the normal readiness deadline.
        Relay.startup_status = 500
        print(f"TPU startup failed ({type(exc).__name__})")


def main() -> None:
    cfg = json.loads(Path("/run/model-worker.json").read_text())
    Relay.token = cfg["token"]
    address = metadata("network-interfaces/0/ip")
    with ThreadingHTTPServer((address, 8081), Relay) as server:
        threading.Thread(target=supervise, args=(cfg,), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
