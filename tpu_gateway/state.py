"""One Firestore document coordinates every Cloud Run replica for a stack."""
from datetime import datetime
from zoneinfo import ZoneInfo
import time
import uuid
from typing import Callable

ZONE = ZoneInfo("America/New_York")
HOURS = "07:00-14:30 America/New_York"


def within_hours(timestamp: float) -> bool:
    local = datetime.fromtimestamp(timestamp, ZONE)
    return 420 <= local.hour * 60 + local.minute < 870


BOOT_SECONDS = 1200
REQUEST_SECONDS = 960
LOCK_SECONDS = 150


class FirestoreStore:
    def __init__(self, project: str, database: str, name: str):
        from google.cloud import firestore

        self.db = firestore.Client(project=project, database=database)
        self.ref = self.db.collection("gateways").document(name)

    def update(self, change: Callable):
        from google.cloud import firestore

        @firestore.transactional
        def commit(transaction):
            current = self.ref.get(transaction=transaction).to_dict() or {}
            previous = current.copy()
            result = change(current)
            if previous != current:
                transaction.set(self.ref, current)
            return result

        return commit(self.db.transaction())


class Lifecycle:
    """All mutations use transactions. Only the tick lock holder touches the TPU API."""

    def __init__(self, store, adapter, idle_seconds: int, clock: Callable = time.time):
        self.store = store
        self.adapter = adapter
        self.idle = idle_seconds
        self.clock = clock

    def _update(self, change: Callable):
        def apply(doc):
            now = self.clock()
            doc.setdefault("state", "stopped")
            doc["leases"] = {k: v for k, v in doc.get("leases", {}).items() if v > now}
            return change(doc, now)

        return self.store.update(apply)

    def status(self) -> dict:
        def read(doc, now):
            return dict(state=doc["state"], model=self.adapter.model,
                        hours=HOURS, open_now=within_hours(now),
                        active_requests=len(doc["leases"]), idle_minutes=self.idle // 60,
                        paused=doc.get("paused", False), detail=doc.get("detail", ""))

        return self._update(read)

    def request(self, operation: str, lease: str = "") -> tuple[str, str, bool]:
        """Return phase, private address (only with a lease), and whether to wake a task."""
        def apply(doc, now):
            wake = False
            if operation == "stop":
                if doc.get("paused") and doc["state"] == "stopped":
                    return "stopped", "", False
                doc.update(paused=True, failure=False)
                if doc["state"] != "stopping":
                    doc.update(state="stopping", detail="Stop requested")
                return doc["state"], "", True
            if not within_hours(now):
                return "closed", "", False
            if doc["state"] == "stopping":
                return "stopping", "", False
            if doc.get("paused") and operation != "warm":
                return "paused", "", False
            if doc["state"] in ("stopped", "failed"):
                doc.update(state="starting", revision=self.adapter.revision, paused=False,
                           started=now, detail="Waiting for worker", submitted=False, failure=False)
                wake = True
            if doc["revision"] != self.adapter.revision:
                doc.update(state="stopping", detail="Model changed. Retry after shutdown.")
                return "stopping", "", True
            if doc["state"] == "ready":
                doc["last"] = now
                if lease:
                    doc["leases"] = {**doc["leases"], lease: now + REQUEST_SECONDS}
                    return "ready", doc["ip"], False
            return doc["state"], "", wake

        return self._update(apply)

    def release(self, lease: str, unhealthy: bool = False) -> None:
        def finish(doc, now):
            if lease in doc["leases"]:
                doc["leases"] = {k: v for k, v in doc["leases"].items() if k != lease}
                doc["last"] = now
                if unhealthy and doc["state"] == "ready":
                    doc.update(state="starting", started=now, detail="Checking worker")

        self._update(finish)

    def tick(self) -> str:
        """Scheduler repairs missed task dispatches and expired controller locks."""
        owner = uuid.uuid4().hex

        def claim(doc, now):
            if doc.get("locked_until", 0) > now:
                return False
            doc.update(owner=owner, locked_until=now + LOCK_SECONDS)
            return True

        if not self._update(claim):
            return "busy"

        def decide(doc, now):
            if doc.get("owner") != owner or doc["locked_until"] <= now:
                return "busy"
            if not within_hours(now):
                # Closing time overrides active leases and pending capacity requests.
                doc["leases"] = {}
                if doc["state"] in ("starting", "ready"):
                    doc.update(state="stopping", detail="Outside serving hours")
            phase = doc["state"]
            if phase in ("starting", "ready") and doc.get("revision") != self.adapter.revision:
                doc.update(state="stopping", detail="Configuration changed")
                phase = "stopping"
            if phase == "ready":
                if not doc["leases"] and now - doc["last"] >= self.idle:
                    doc.update(state="stopping", detail="Idle timeout")
                elif observed == "ready":
                    doc["ip"] = ip
                    return "ready"
                else:
                    doc.update(state="starting", started=now, detail="Checking worker")
            if doc["state"] == "starting":
                missing = observed == "absent" and doc.get("submitted") and now - doc["started"] >= 180
                if missing or now - doc["started"] >= BOOT_SECONDS or observed in ("failed", "deleting"):
                    doc.update(state="stopping", detail="Worker failed or timed out", failure=True)
                elif observed == "ready":
                    doc.update(state="ready", last=now, ip=ip, detail="")
                    return "ready"
                elif observed == "absent" and not doc.get("submitted"):
                    # Persist intent before the RPC. A lost response must not duplicate creation.
                    doc["submitted"] = True
                    doc["detail"] = "Requesting TPU"
                    return "create"
                else:
                    doc["detail"] = ("Waiting for TPU capacity" if observed in ("absent", "queued")
                                     else "Worker starting")
                    return "starting"
            if doc["leases"]:
                return "draining"
            if observed == "absent":
                paused = doc.get("paused", False)
                if doc.get("failure") or doc["state"] == "failed":
                    doc.clear()
                    doc.update(state="failed", paused=paused, detail="Worker failed or timed out")
                    return "failed"
                doc.clear()
                doc.update(state="stopped", paused=paused)
                return "stopped"
            doc["state"] = "stopping"
            return "deleting" if observed == "deleting" else "delete"

        def unlock(doc, now):
            if doc.get("owner") == owner:
                doc.pop("owner")
                doc.pop("locked_until")

        def reject(doc, now):
            if doc.get("owner") == owner and doc["state"] == "starting":
                # A timeout may still have created a billable worker. Drain before retrying.
                doc.update(state="stopping", detail="TPU submission failed", failure=True)

        try:
            observed, ip = self.adapter.inspect()
            action = self._update(decide)
            if action == "create":
                try:
                    self.adapter.create()
                except Exception:
                    self._update(reject)
                    raise
            elif action == "delete":
                self.adapter.delete()
            return action
        finally:
            self._update(unlock)
