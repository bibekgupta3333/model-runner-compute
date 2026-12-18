"""One fail-safe idle check for a dedicated Linux inference VM."""

import argparse
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import time

STATE = Path("/run/model-runner-idle.json")
PORTS = {11434, 8000, 30000, 8443}
RUNNERS = {"ollama", "colibri", "sglang"}


def command(*args: str) -> str:
    return subprocess.check_output(args, text=True, timeout=15, stderr=subprocess.PIPE)


def counters() -> dict:
    ids = command("docker", "ps", "-aq", "--filter", "label=com.docker.compose.service").split()
    if not ids:
        raise ValueError("no Compose containers")
    result = {}
    for container in json.loads(command("docker", "inspect", *ids)):
        service = container["Config"]["Labels"]["com.docker.compose.service"]
        if service not in RUNNERS:
            continue
        status = container["State"]
        if not status["Running"] or status["Health"]["Status"] != "healthy":
            raise ValueError(f"{service} is not healthy")
        # Docker's displayed network totals are rounded. Ignore in-container
        # loopback traffic from health checks and read exact interface bytes.
        dev = Path(f"/proc/{int(status['Pid'])}/net/dev").read_text()
        interfaces = {}
        for line in dev.splitlines()[2:]:
            name, values = line.split(":", 1)
            if name.strip() != "lo":
                fields = values.split()
                interfaces[name.strip()] = [int(fields[0]), int(fields[8])]
        if not interfaces:
            raise ValueError("no container network interfaces")
        result[container["Id"]] = [status["StartedAt"], interfaces]
    if not result:
        raise ValueError("no runner containers")
    return result


def connected() -> bool:
    for line in command("ss", "-Hnt", "state", "established").splitlines():
        # Check both directions for local proxy and SSH tunnel connections.
        if any(int(addr.rsplit(":", 1)[1]) in PORTS for addr in line.split()[-2:]):
            return True
    return False


def sample(previous: dict, traffic: dict, active: bool, now: int) -> dict:
    # A missed timer run or an unreadable sample interrupts the idle period.
    continuous = (previous.get("traffic") == traffic and not active
                  and 0 <= now - previous["checked"] <= 150)
    since = previous["since"] if continuous else now
    return {"traffic": traffic, "checked": now, "since": since}


def check(minutes: int, dry_run: bool) -> None:
    previous = json.loads(STATE.read_text()) if STATE.exists() else {}
    traffic = counters()
    active = connected()
    state = sample(previous, traffic, active, int(time.monotonic()))
    idle = state["checked"] - state["since"]
    due = idle >= minutes * 60
    if due and (connected() or counters() != traffic):
        state["since"] = state["checked"]
        idle, due = 0, False
    if not dry_run:
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        tmp.replace(STATE)
    print(json.dumps({"runners": len(traffic), "active": active, "idle_seconds": idle,
                      "threshold_minutes": minutes, "dry_run": dry_run, "due": due}), flush=True)
    if due and not dry_run:
        command("systemctl", "poweroff")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.minutes < 1:
        parser.error("--minutes must be positive")
    with STATE.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            check(args.minutes, args.dry_run)
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError,
                subprocess.SubprocessError) as exc:
            if not args.dry_run:
                STATE.unlink(missing_ok=True)
            print(json.dumps({"error": type(exc).__name__, "due": False}))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
