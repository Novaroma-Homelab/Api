# ============================================================
# IMPORTS
# ============================================================
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import ConfigDict, BaseModel, Field
from sqlalchemy.orm import Session

from app.deps import get_db
from app.device_types import DEVICE_TYPES
from app.models import Device, DeviceCommand, User, UserGrant
from app.security import get_current_user, require_admin, require_super_admin

# ============================================================
# ROUTER SETUP
# ============================================================
router = APIRouter(prefix="/devices", tags=["devices"])

COMMAND_TTL_S = 30          # a queued command that nobody fetched in time is dropped, never run late
MAX_PENDING_COMMANDS = 5
MAX_COMMANDS_PER_SYNC = 8
MAX_STATE_BYTES = 2048
MAX_CONFIG_BYTES = 2048
HEALTH_VALUES = Literal["ok", "warning", "error", "killed"]
SUPER_ROLES = ("superAdmin", "Root")
WATCH_FOR_S = 60            # after a user looked or sent a command, the device is told to sync fast
FAST_SYNC_S = 2
MAX_CONSOLE_LINE = 120
RESULT_GRACE_S = 300        # a delivered command without a result after this long is marked 'unconfirmed'
COMMAND_STATUSES = Literal["pending", "delivered", "done", "failed", "expired", "unconfirmed"]
ADMIN_ROLES = ("admin", "superAdmin", "Root")

# ============================================================
# ROUTE SCHEMA
# ============================================================
# Admin:   POST /devices                      register a device (type: discobox, generic, hardware, software)
#          PATCH /devices/{slug}              rename, change expected interval; superAdmin: is_active (server-side
#                                             block), signal_active (device-side stop signal), config
#          DELETE /devices/{slug}             remove the device with its commands and grants (superAdmin)
#          POST /devices/{slug}/tokens        issue or rotate the device token (shown once, 201)
#          DELETE /devices/{slug}/tokens      revoke the token
#          PUT /devices/{slug}/grants/{uid}   give a user read / control / none
# User:    GET /devices?type=                 devices the user may read
#          GET /devices/{slug}                one device                                (read)
#          GET /devices/{slug}/state          last reported state, online flag, age   (read)
#          POST /devices/{slug}/commands      queue a command                         (control)
#          GET /devices/{slug}/commands/{id}  status of a command                     (read)
# Admin:   GET /devices/{slug}/commands       the command log (who sent what, when, result), newest first,
#                                             ?limit&before_id&status&action
# Device:  POST /devices/{slug}/sync          state, health, config + results in; commands, active signal and
#                                             config out (device token)
#
# Control implies read. Admins (admin, superAdmin, Root) hold every device permission.
# ============================================================

# ============================================================
# PYDANTIC MODELS
# ============================================================
class DeviceCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{'slug': 'discobox', 'name': 'Discobox', 'type': 'discobox', 'expected_interval_s': 30}]})
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,48}$")
    name: str = Field(min_length=1, max_length=100)
    type: str
    expected_interval_s: int = Field(30, ge=5, le=3600)


class DeviceUpdate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{'name': 'Discobox (living room)', 'expected_interval_s': 30}]})
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    expected_interval_s: Optional[int] = Field(None, ge=5, le=3600)
    is_active: Optional[bool] = None         # superAdmin: server-side block
    signal_active: Optional[bool] = None     # superAdmin: stop signal the device reads in its sync answer
    config: Optional[dict] = None            # superAdmin


class GrantBody(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{'level': 'control'}]})
    level: Literal["read", "control", "none"]


class CommandCreate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{'action': 'start'}]})
    action: str = Field(min_length=1, max_length=32)
    params: Optional[dict] = None


class SyncResult(BaseModel):
    id: int
    ok: bool
    message: Optional[str] = Field(None, max_length=200)


class SyncBody(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{'state': {'playing': True, 'track': 3, 'volume': 12}, 'health': 'ok', 'results': [{'id': 1, 'ok': True, 'message': 'started'}]}]})
    state: Optional[dict] = None
    health: Optional[HEALTH_VALUES] = None
    config: Optional[dict] = None
    results: list[SyncResult] = Field(default_factory=list, max_length=MAX_COMMANDS_PER_SYNC)


class DeviceOut(BaseModel):
    """A registered device. `config` is only sent to admins."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "slug": "discobox", "name": "Discobox", "type": "discobox", "is_active": True, "signal_active": True, "health": "ok",
        "expected_interval_s": 30, "last_seen": "2026-12-10T09:00:00Z", "has_token": True, "config": {"led": True}}]})

    slug: str
    name: str
    type: str
    is_active: bool = Field(description="Server-side block: a disabled device is refused.")
    signal_active: Optional[bool] = Field(None, description="The stop signal the device reads in its sync answer.")
    health: Optional[str] = Field(None, description="What the device last reported: ok, warning, error, killed, or unknown.")
    expected_interval_s: int
    last_seen: Optional[str] = Field(None, description="UTC, ISO 8601. Null until the device first calls in.")
    has_token: bool
    config: Optional[dict] = Field(None, description="Free-form settings. Admins only.")


class DeviceToken(BaseModel):
    """The device token. It is shown once and stored only as a hash."""
    model_config = ConfigDict(json_schema_extra={"examples": [{"slug": "discobox", "token": "dvc_YOUR_DEVICE_TOKEN"}]})

    slug: str
    token: str = Field(description="Give it to the device. Send it as `Authorization: Bearer <token>` to the sync endpoint.")


class DeviceGrant(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"slug": "discobox", "user_id": 2, "level": "control"}]})

    slug: str
    user_id: int
    level: Literal["read", "control", "none"]


class DeviceState(BaseModel):
    """What the device last reported, and whether it is online."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "slug": "discobox", "type": "discobox", "is_active": True, "health": "ok", "online": True,
        "last_seen": "2026-12-10T09:00:00Z", "age_s": 4.2, "state": {"playing": True, "track": 3, "volume": 12}}]})

    slug: str
    type: str
    is_active: bool
    health: Optional[str] = None
    online: bool = Field(description="True when the device called in within three of its expected intervals.")
    last_seen: Optional[str] = None
    age_s: Optional[float] = Field(None, description="Seconds since the last call.")
    state: Optional[dict] = Field(None, description="Whatever the device reports; its shape depends on the device type.")
    config: Optional[dict] = Field(None, description="Admins only.")


class CommandOut(BaseModel):
    """A queued command."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "id": 41, "action": "start", "status": "pending", "result": None,
        "created_at": "2026-12-10T09:00:00Z", "expires_at": "2026-12-10T09:00:30Z"}]})

    id: int
    action: str
    status: COMMAND_STATUSES = Field(description="pending until the device collects it, then delivered, then done or failed; "
                                                 "expired when it waited too long, unconfirmed when no result came back.")
    result: Optional[str] = Field(None, description="The device's message about the outcome.")
    created_at: str
    expires_at: str


class CommandUser(BaseModel):
    id: int
    username: Optional[str] = Field(None, description="Null when the account was deleted.")


class CommandLogItem(CommandOut):
    """A command in the log: who sent it, with params and times."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "id": 41, "action": "start", "status": "done", "result": "started", "created_at": "2026-12-10T09:00:00Z",
        "expires_at": "2026-12-10T09:00:30Z", "params": None, "user": {"id": 2, "username": "alice"},
        "delivered_at": "2026-12-10T09:00:03Z", "completed_at": "2026-12-10T09:00:04Z"}]})

    params: Optional[dict] = None
    user: CommandUser
    delivered_at: Optional[str] = None
    completed_at: Optional[str] = None


class CommandLog(BaseModel):
    """Newest first. Pass `next_before_id` as `before_id` to get the next page."""
    model_config = ConfigDict(json_schema_extra={"examples": [{"items": [{
        "id": 41, "action": "start", "status": "done", "result": "started", "created_at": "2026-12-10T09:00:00Z",
        "expires_at": "2026-12-10T09:00:30Z", "params": None, "user": {"id": 2, "username": "alice"},
        "delivered_at": "2026-12-10T09:00:03Z", "completed_at": "2026-12-10T09:00:04Z"}], "next_before_id": None}]})

    items: list[CommandLogItem]
    next_before_id: Optional[int] = Field(None, description="Null on the last page.")


class SyncCommand(BaseModel):
    id: int = Field(description="Report the outcome under this id in the next sync.")
    action: str
    params: Optional[dict] = None


class SyncReply(BaseModel):
    """What the device gets back: its commands, when to call again, the stop signal and its stored config."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "commands": [{"id": 41, "action": "start"}], "next_sync_s": 3, "active": True, "config": {"led": True}}]})

    commands: list[SyncCommand]
    next_sync_s: int = Field(description="Seconds until the next sync. Short while a user is watching the device.")
    active: bool = Field(description="False is the stop signal: the device should stop what it is doing.")
    config: Optional[dict] = Field(None, description="Only present when a config is stored.")


# ============================================================
# HELPERS
# ============================================================
def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() + "Z" if value else None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _device_out(device: Device, include_config: bool = False) -> dict:
    out = {
        "slug": device.slug,
        "name": device.name,
        "type": device.type,
        "is_active": device.is_active,
        "signal_active": device.signal_active,
        "health": device.health,
        "expected_interval_s": device.expected_interval_s,
        "last_seen": _iso(device.last_seen),
        "has_token": bool(device.token_hash),
    }
    if include_config:
        out["config"] = device.config
    return out


def _json_size(value) -> int:
    return len(json.dumps(value, separators=(",", ":")).encode())


def remove_device(db: Session, device: Device) -> None:
    db.query(DeviceCommand).filter(DeviceCommand.device_id == device.id).delete(synchronize_session=False)
    db.query(UserGrant).filter(UserGrant.scope.in_({f"device:{device.slug}:read", f"device:{device.slug}:control"})
                               ).delete(synchronize_session=False)
    db.delete(device)
    db.commit()


def _command_out(cmd: DeviceCommand) -> dict:
    return {
        "id": cmd.id,
        "action": cmd.action,
        "status": cmd.status,
        "result": cmd.result,
        "created_at": _iso(cmd.created_at),
        "expires_at": _iso(cmd.expires_at),
    }


def _command_log_out(cmd: DeviceCommand, username: Optional[str]) -> dict:
    return {
        **_command_out(cmd),
        "params": cmd.params,
        "user": {"id": cmd.user_id, "username": username},
        "delivered_at": _iso(cmd.delivered_at),
        "completed_at": _iso(cmd.completed_at),
    }


def _scopes(slug: str, level: str) -> set[str]:
    control = f"device:{slug}:control"
    return {control} if level == "control" else {f"device:{slug}:read", control}


def _has_scope(db: Session, user: User, slug: str, level: str) -> bool:
    if user.role in ADMIN_ROLES:
        return True
    grant = db.query(UserGrant).filter(UserGrant.user_id == user.id, UserGrant.scope.in_(_scopes(slug, level))).first()
    return grant is not None


def _authorized_device(db: Session, user: User, slug: str, level: str) -> Device:
    # Users without the permission always get 403, so they cannot probe which devices exist.
    if not _has_scope(db, user, slug, level):
        raise HTTPException(status_code=403, detail="Missing permission for this device")
    device = db.query(Device).filter(Device.slug == slug).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    return device


def _expire_stale(db: Session, device: Device, now: datetime) -> None:
    for cmd in db.query(DeviceCommand).filter(DeviceCommand.device_id == device.id, DeviceCommand.status == "pending",
                                              DeviceCommand.expires_at <= now):
        cmd.status = "expired"
    # Delivered but no result ever came back: it may or may not have run, so it is neither done nor failed.
    for cmd in db.query(DeviceCommand).filter(DeviceCommand.device_id == device.id, DeviceCommand.status == "delivered",
                                              DeviceCommand.delivered_at <= now - timedelta(seconds=RESULT_GRACE_S)):
        cmd.status = "unconfirmed"


def _watch(device: Device, now: datetime) -> None:
    if not device.watched_until or device.watched_until < now + timedelta(seconds=WATCH_FOR_S // 2):
        device.watched_until = now + timedelta(seconds=WATCH_FOR_S)


def device_from_token(
    slug: str,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> Device:
    """The device authenticates with its own bearer token; user logins never work here and vice versa."""
    token = authorization[7:].strip() if authorization and authorization.startswith("Bearer ") else ""
    device = db.query(Device).filter(Device.slug == slug).first()
    stored = device.token_hash if device and device.token_hash else ""
    # Compare even when nothing matches, so a missing device or token costs the same as a wrong one.
    matches = hmac.compare_digest(_hash(token), stored or "0" * 64)
    if not (matches and token and stored):
        raise HTTPException(status_code=401, detail="Invalid device token", headers={"WWW-Authenticate": "Bearer"})
    if not device.is_active:
        raise HTTPException(status_code=403, detail="Device is disabled")
    return device


def _validate_command(user: User, device: Device, body: CommandCreate) -> None:
    spec = DEVICE_TYPES.get(device.type, DEVICE_TYPES["generic"])
    if body.action in spec["root_commands"]:
        if user.role != "Root":
            raise HTTPException(status_code=403, detail="Root only")
    elif body.action not in spec["commands"]:
        raise HTTPException(status_code=422, detail=f"Unknown command for a {device.type} device")
    if body.action == "console":
        line = (body.params or {}).get("line")
        if (not isinstance(line, str) or not 1 <= len(line) <= MAX_CONSOLE_LINE
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in line)):
            raise HTTPException(status_code=422, detail="console needs params.line (1-120 printable characters)")
        body.params = {"line": line}
    elif body.params:
        raise HTTPException(status_code=422, detail="This command takes no params")


# ============================================================
# ENDPOINTS: registry (admin)
# ============================================================
@router.post("", status_code=201, response_model=DeviceOut, response_model_exclude_unset=True)
def create_device(body: DeviceCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Register a device. Admin. Types: discobox, generic, hardware, software."""
    if body.type not in DEVICE_TYPES:
        raise HTTPException(status_code=422, detail="Unknown device type")
    if db.query(Device).filter(Device.slug == body.slug).first():
        raise HTTPException(status_code=409, detail="A device with this slug already exists")
    device = Device(slug=body.slug, name=body.name, type=body.type, expected_interval_s=body.expected_interval_s)
    db.add(device)
    db.commit()
    db.refresh(device)
    return _device_out(device, include_config=True)


@router.patch("/{slug}", response_model=DeviceOut, response_model_exclude_unset=True)
def update_device(slug: str, body: DeviceUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Rename a device or change its interval (admin). Server-side block, device-side stop signal and config need a super admin."""
    device = db.query(Device).filter(Device.slug == slug).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    changes = body.model_dump(exclude_none=True)
    if {"is_active", "signal_active", "config"} & set(changes) and admin.role not in SUPER_ROLES:
        raise HTTPException(status_code=403, detail="Super Admin only")
    if "config" in changes and _json_size(changes["config"]) > MAX_CONFIG_BYTES:
        raise HTTPException(status_code=413, detail=f"Config larger than {MAX_CONFIG_BYTES} bytes")
    for field, value in changes.items():
        setattr(device, field, value)
    db.commit()
    return _device_out(device, include_config=True)


@router.delete("/{slug}", status_code=204)
def delete_device(slug: str, db: Session = Depends(get_db), super_admin: User = Depends(require_super_admin)):
    """Remove a device together with its commands and grants. Super admin."""
    device = db.query(Device).filter(Device.slug == slug).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    remove_device(db, device)
    return Response(status_code=204)


@router.post("/{slug}/tokens", status_code=201, response_model=DeviceToken)
def issue_token(slug: str, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Issue or rotate the device token. It is shown once; only a hash is stored. Admin."""
    device = db.query(Device).filter(Device.slug == slug).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    token = "dvc_" + secrets.token_urlsafe(32)
    device.token_hash = _hash(token)
    db.commit()
    return {"slug": slug, "token": token}


@router.delete("/{slug}/tokens", status_code=204)
def revoke_token(slug: str, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Revoke the device token: the device can no longer sync. Admin."""
    device = db.query(Device).filter(Device.slug == slug).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    device.token_hash = None
    db.commit()
    return Response(status_code=204)


@router.put("/{slug}/grants/{user_id}", response_model=DeviceGrant)
def set_grant(slug: str, user_id: int, body: GrantBody, db: Session = Depends(get_db),
              admin: User = Depends(require_admin)):
    """Give a user `read`, `control` or no access to one device. Admin."""
    if not db.query(Device).filter(Device.slug == slug).first():
        raise HTTPException(status_code=404, detail="Device not found")
    if not db.get(User, user_id):
        raise HTTPException(status_code=404, detail="User not found")
    db.query(UserGrant).filter(UserGrant.user_id == user_id,
                               UserGrant.scope.in_({f"device:{slug}:read", f"device:{slug}:control"})
                               ).delete(synchronize_session=False)
    if body.level != "none":
        db.add(UserGrant(user_id=user_id, scope=f"device:{slug}:{body.level}"))
    db.commit()
    return {"slug": slug, "user_id": user_id, "level": body.level}


# ============================================================
# ENDPOINTS: users
# ============================================================
@router.get("", response_model=list[DeviceOut], response_model_exclude_unset=True)
def list_devices(type: Optional[str] = Query(None), db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """Devices you may read (admins: all). Optionally only one type."""
    if type is not None and type not in DEVICE_TYPES:
        raise HTTPException(status_code=422, detail="Unknown device type")
    query = db.query(Device).order_by(Device.slug)
    devices = (query.filter(Device.type == type) if type else query).all()
    if user.role in ADMIN_ROLES:
        return [_device_out(d, include_config=True) for d in devices]
    granted = {g.scope[len("device:"):g.scope.rfind(":")]
               for g in db.query(UserGrant).filter(UserGrant.user_id == user.id, UserGrant.scope.like("device:%"))}
    return [_device_out(d) for d in devices if d.slug in granted]


@router.get("/{slug}", response_model=DeviceOut, response_model_exclude_unset=True)
def get_device(slug: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """One device. Needs the `read` permission on it (admins always have it); `config` is shown to admins only."""
    device = _authorized_device(db, user, slug, "read")
    return _device_out(device, include_config=user.role in ADMIN_ROLES)


@router.get("/{slug}/state", response_model=DeviceState, response_model_exclude_unset=True)
def get_state(slug: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Last reported state, health and whether the device is online. Needs the `read` permission on the device (admins always have it). Asking also makes the device sync faster for a minute."""
    device = _authorized_device(db, user, slug, "read")
    now = _now()
    _watch(device, now)
    db.commit()
    age = (now - device.last_seen).total_seconds() if device.last_seen else None
    out = {
        "slug": device.slug,
        "type": device.type,
        "is_active": device.is_active,
        "health": device.health,
        "online": age is not None and age <= 3 * device.expected_interval_s,
        "last_seen": _iso(device.last_seen),
        "age_s": None if age is None else round(age, 1),
        "state": device.state,
    }
    if user.role in ADMIN_ROLES:
        out["config"] = device.config
    return out


@router.post("/{slug}/commands", status_code=202, response_model=CommandOut)
def queue_command(slug: str, body: CommandCreate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Queue a command for the device. Needs the `control` permission on it (admins always have it). Commands expire after 30 seconds; `console` is Root only."""
    device = _authorized_device(db, user, slug, "control")
    if not device.is_active:
        raise HTTPException(status_code=409, detail="Device is disabled")
    _validate_command(user, device, body)
    now = _now()
    _expire_stale(db, device, now)
    pending = db.query(DeviceCommand).filter(DeviceCommand.device_id == device.id,
                                             DeviceCommand.status == "pending").count()
    if pending >= MAX_PENDING_COMMANDS:
        raise HTTPException(status_code=429, detail="Too many queued commands for this device",
                            headers={"Retry-After": str(COMMAND_TTL_S)})
    cmd = DeviceCommand(device_id=device.id, user_id=user.id, action=body.action, params=body.params,
                        status="pending", created_at=now, expires_at=now + timedelta(seconds=COMMAND_TTL_S))
    db.add(cmd)
    _watch(device, now)
    db.commit()
    db.refresh(cmd)
    return _command_out(cmd)


@router.get("/{slug}/commands", response_model=CommandLog)
def command_log(
    slug: str,
    limit: int = Query(50, ge=1, le=100),
    before_id: Optional[int] = Query(None, ge=1),
    status: Optional[COMMAND_STATUSES] = None,
    action: Optional[str] = Query(None, min_length=1, max_length=32),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """The command log: who sent which command and when, with params and result. Admin."""
    device = db.query(Device).filter(Device.slug == slug).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    _expire_stale(db, device, _now())
    db.commit()
    query = (db.query(DeviceCommand, User.username)
             .outerjoin(User, User.id == DeviceCommand.user_id)
             .filter(DeviceCommand.device_id == device.id))
    if before_id:
        query = query.filter(DeviceCommand.id < before_id)
    if status:
        query = query.filter(DeviceCommand.status == status)
    if action:
        query = query.filter(DeviceCommand.action == action)
    rows = query.order_by(DeviceCommand.id.desc()).limit(limit + 1).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return {"items": [_command_log_out(cmd, username) for cmd, username in rows],
            "next_before_id": rows[-1][0].id if more else None}


@router.get("/{slug}/commands/{command_id}", response_model=CommandOut)
def get_command(slug: str, command_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Status of one command. Needs the `read` permission on the device."""
    device = _authorized_device(db, user, slug, "read")
    _expire_stale(db, device, _now())
    db.commit()
    cmd = db.get(DeviceCommand, command_id)
    if not cmd or cmd.device_id != device.id:
        raise HTTPException(status_code=404, detail="Command not found")
    return _command_out(cmd)


# ============================================================
# ENDPOINTS: the device itself
# ============================================================
@router.post("/{slug}/sync", response_model=SyncReply, response_model_exclude_unset=True)
def sync(slug: str, body: SyncBody, db: Session = Depends(get_db), device: Device = Depends(device_from_token)):
    """Called by the device itself with its own device token (`Authorization: Bearer dvc_...`), never with a user login. Sends state, health, config and command results; the answer holds queued commands, the next poll interval, the `active` stop signal and the stored config."""
    if body.state is not None and _json_size(body.state) > MAX_STATE_BYTES:
        raise HTTPException(status_code=413, detail=f"State larger than {MAX_STATE_BYTES} bytes")
    if body.config is not None and _json_size(body.config) > MAX_CONFIG_BYTES:
        raise HTTPException(status_code=413, detail=f"Config larger than {MAX_CONFIG_BYTES} bytes")
    now = _now()
    device.last_seen = now
    device.health = body.health or "ok"          # a device that reports no health is presumed fine
    if body.state is not None:
        device.state = body.state
    if body.config is not None:
        device.config = body.config
    for result in body.results:
        cmd = db.get(DeviceCommand, result.id)
        if cmd and cmd.device_id == device.id and cmd.status in ("delivered", "unconfirmed"):
            cmd.status = "done" if result.ok else "failed"
            cmd.result = result.message
            cmd.completed_at = now
    _expire_stale(db, device, now)
    queued = (db.query(DeviceCommand)
              .filter(DeviceCommand.device_id == device.id, DeviceCommand.status == "pending")
              .order_by(DeviceCommand.id).limit(MAX_COMMANDS_PER_SYNC).all())
    commands = []
    for cmd in queued:
        # Claim the row with a conditional update so two overlapping syncs can never both deliver it.
        claimed = (db.query(DeviceCommand)
                   .filter(DeviceCommand.id == cmd.id, DeviceCommand.status == "pending")
                   .update({"status": "delivered", "delivered_at": now}, synchronize_session=False))
        if not claimed:
            continue
        item = {"id": cmd.id, "action": cmd.action}
        if cmd.params:
            item["params"] = cmd.params
        commands.append(item)
    watched = device.watched_until is not None and device.watched_until > now
    db.commit()
    reply = {"commands": commands, "next_sync_s": FAST_SYNC_S if watched else device.expected_interval_s,
             "active": device.signal_active}
    if device.config is not None:
        reply["config"] = device.config
    return reply
