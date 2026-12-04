"""Per-part health. Every part has its own state; the overall status is derived from the parts.

Upstream APIs are judged by how they really answer (passive, so no quota is spent on probes): a 5xx or a network
error counts against an API, a 4xx does not (the upstream is alive). Repeated failures open that API's circuit
breaker, which fails fast and lets one probe through after a growing cooldown: this is how an upstream "restarts".
"""
import math
import os
import threading
import time
from datetime import datetime, timezone
from typing import Callable, Optional

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import API_REGISTRY
from app.db import engine
from app.models import ApiConfig, Device

UP, DEGRADED, DOWN, RECOVERING, DISABLED, UNKNOWN = "up", "degraded", "down", "recovering", "disabled", "unknown"

FAILURE_THRESHOLD = 5
COOLDOWN_S = 30.0
MAX_COOLDOWN_S = 300.0
PROBE_TIMEOUT_S = 30.0


def _iso(epoch: Optional[float]) -> Optional[str]:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


class CircuitBreaker:
    def __init__(self, name: str, failure_threshold: int = FAILURE_THRESHOLD, cooldown_s: float = COOLDOWN_S,
                 max_cooldown_s: float = MAX_COOLDOWN_S, probe_timeout_s: float = PROBE_TIMEOUT_S,
                 clock: Callable[[], float] = time.monotonic):
        self.name = name
        self._threshold = failure_threshold
        self._base_cooldown = cooldown_s
        self._max_cooldown = max_cooldown_s
        self._probe_timeout = probe_timeout_s
        self._clock = clock
        self._lock = threading.Lock()
        self._state = "closed"          # closed, open, half_open
        self._cooldown = cooldown_s
        self._opened_at = 0.0
        self._probe_started: Optional[float] = None
        self.failures = 0               # consecutive
        self.recoveries = 0
        self.last_error: Optional[str] = None
        self.last_ok: Optional[float] = None

    @property
    def status(self) -> str:
        if self._state == "open":
            return DOWN
        if self._state == "half_open":
            return RECOVERING
        return DEGRADED if self.failures else UP

    @property
    def observed(self) -> bool:
        return bool(self.last_ok or self.failures or self.recoveries or self.last_error)

    def retry_in_s(self) -> int:
        if self._state != "open":
            return 0
        return max(0, math.ceil(self._cooldown - (self._clock() - self._opened_at)))

    def allow(self) -> bool:
        with self._lock:
            now = self._clock()
            if self._state == "closed":
                return True
            if self._state == "open":
                if now - self._opened_at < self._cooldown:
                    return False
                self._state = "half_open"
            # half_open: exactly one probe at a time, unless the last probe never reported back
            if self._probe_started is not None and now - self._probe_started < self._probe_timeout:
                return False
            self._probe_started = now
            return True

    def record_success(self) -> None:
        with self._lock:
            if self._state == "open":
                return
            if self._state == "half_open":
                self.recoveries += 1
            self._state = "closed"
            self._cooldown = self._base_cooldown
            self._probe_started = None
            self.failures = 0
            self.last_ok = time.time()

    def record_failure(self, error: str) -> None:
        with self._lock:
            if self._state == "open":
                return
            self.failures += 1
            self.last_error = error
            if self._state == "half_open":
                self._cooldown = min(self._cooldown * 2, self._max_cooldown)
                self._open()
            elif self.failures >= self._threshold:
                self._open()

    def record_neutral(self) -> None:
        """The call ended without telling us anything about the upstream (cancelled, for example)."""
        with self._lock:
            self._probe_started = None

    def _open(self) -> None:
        self._state = "open"
        self._opened_at = self._clock()
        self._probe_started = None


# ---- registry ----------------------------------------------------------------------------------------------
_breakers: dict[str, CircuitBreaker] = {}
_registry_lock = threading.Lock()
db_state: dict = {"consecutive_failures": 0, "last_error": None, "last_ok": None}   # kept by the database watchdog
task_states: Callable[[], dict] = lambda: {}                                         # set by the app: supervised tasks


def breaker(name: str) -> CircuitBreaker:
    with _registry_lock:
        if name not in _breakers:
            _breakers[name] = CircuitBreaker(name)
        return _breakers[name]


def reset() -> None:
    with _registry_lock:
        _breakers.clear()
    db_state.update(consecutive_failures=0, last_error=None, last_ok=None)


# ---- upstream guard ----------------------------------------------------------------------------------------
UPSTREAM_HOSTS = {
    "api.openweathermap.org": "openweather", "pro.openweathermap.org": "openweather",
    "api.geoapify.com": "geoapify",
    "api.ipregistry.co": "ipregistry",
    "search.ch": "telephone",
    "api.nasa.gov": "nasa",
    "openlibrary.org": "openlibrary", "covers.openlibrary.org": "openlibrary", "s3.us.archive.org": "openlibrary",
    "api.pushcut.io": "pushcut",
    "api.sercraft.ch": "grade",
}


def upstream_for_host(host: Optional[str]) -> Optional[str]:
    return UPSTREAM_HOSTS.get((host or "").lower())


class UpstreamUnavailable(httpx.RequestError):
    """Raised instead of calling an upstream whose breaker is open."""

    def __init__(self, api: str, retry_in_s: int):
        super().__init__(f"{api} is temporarily unavailable")
        self.api = api
        self.retry_in_s = retry_in_s


_original_send = httpx.AsyncClient.send


async def _guarded_send(self, request, *args, **kwargs):
    api = upstream_for_host(request.url.host)
    if api is None:
        return await _original_send(self, request, *args, **kwargs)
    guard = breaker(api)
    if not guard.allow():
        raise UpstreamUnavailable(api, guard.retry_in_s())
    try:
        response = await _original_send(self, request, *args, **kwargs)
    except httpx.RequestError as exc:
        guard.record_failure(type(exc).__name__)
        raise
    except BaseException:
        guard.record_neutral()
        raise
    if response.status_code >= 500:
        guard.record_failure(str(response.status_code))
    else:
        guard.record_success()
    return response


def install_upstream_guard() -> None:
    """Wrap httpx.AsyncClient.send once, so every upstream call in every route is observed and guarded."""
    if httpx.AsyncClient.send is not _guarded_send:
        httpx.AsyncClient.send = _guarded_send


# ---- parts -------------------------------------------------------------------------------------------------
def probe_database() -> None:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))


def critical_names() -> set[str]:
    raw = os.environ.get("HEALTH_CRITICAL", "database")
    return {name.strip() for name in raw.split(",") if name.strip()}


def collect_components(db: Session) -> list[dict]:
    critical = critical_names()
    parts: list[dict] = []

    def add(name: str, kind: str, status: str, **extra) -> None:
        parts.append({"name": name, "kind": kind, "status": status, "critical": name in critical, **extra})

    try:
        probe_database()
        add("database", "database", UP, consecutive_failures=db_state["consecutive_failures"],
            last_error=db_state["last_error"], last_ok=_iso(db_state["last_ok"]))
    except Exception as exc:
        add("database", "database", DOWN, consecutive_failures=db_state["consecutive_failures"],
            last_error=type(exc).__name__, last_ok=_iso(db_state["last_ok"]))

    for name, task in sorted(task_states().items()):
        status = {"up": UP, "recovering": RECOVERING}.get(task["status"], UNKNOWN)
        add(f"task:{name}", "task", status, restarts=task["restarts"], last_error=task["last_error"])

    configs = {row.api_name: row for row in db.query(ApiConfig)}
    for api in sorted(API_REGISTRY):
        row = configs.get(api)
        guard = _breakers.get(api)
        if not row or not row.is_active:
            status = DISABLED
        elif guard is None or not guard.observed:
            status = UNKNOWN
        else:
            status = guard.status
        add(f"upstream:{api}", "upstream", status,
            failures=guard.failures if guard else 0, recoveries=guard.recoveries if guard else 0,
            last_error=guard.last_error if guard else None, last_ok=_iso(guard.last_ok) if guard else None,
            retry_in_s=guard.retry_in_s() if guard else 0)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for device in db.query(Device).order_by(Device.slug):
        age = (now - device.last_seen).total_seconds() if device.last_seen else None
        if not device.is_active:
            status = DISABLED
        elif age is None:
            status = UNKNOWN
        elif age > 3 * device.expected_interval_s:
            status = DOWN
        else:
            status = {"warning": DEGRADED, "error": DOWN, "killed": DOWN}.get(device.health, UP)
        add(f"device:{device.slug}", "device", status, health=device.health,
            last_seen=device.last_seen.isoformat() + "Z" if device.last_seen else None,
            age_s=None if age is None else round(age, 1))
    return parts


def compute_overall(components: list[dict]) -> str:
    overall = "ok"
    for part in components:
        status = part["status"]
        if status in (UP, UNKNOWN, DISABLED):
            continue
        if part["critical"] and status == DOWN:
            return "down"
        overall = "degraded"
    return overall
