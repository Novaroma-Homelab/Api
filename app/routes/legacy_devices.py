# ============================================================
# IMPORTS
# ============================================================
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict, BaseModel
from sqlalchemy.orm import Session

from app.deps import get_db
from app.migrations import LEGACY_INTERVAL_S, slugify
from app.models import Device, User
from app.routes.devices import remove_device
from app.security import get_current_user, require_admin, require_super_admin

# ============================================================
# ROUTER SETUP
# ============================================================
# The unversioned /hardware, /software and /settings/hardware|software endpoints, kept for existing clients (the
# SDKs log in as a user and push heartbeats). Their data lives in the device model: an entry is a Device of type
# "hardware" or "software", found by its legacy name. New code should use /v1/devices.
#
# GET    /{kind}                   list entries                     any authenticated user
# GET    /{kind}/{name}            one entry (503 when blocked)     any authenticated user
# POST   /{kind}/{name}/heartbeat  entry pushes its status          any authenticated user
# GET    /settings/{kind}          list with settings               admin+
# POST   /settings/{kind}          register                         admin+
# PUT    /settings/{kind}/{name}   enable/disable, config           superAdmin+
# DELETE /settings/{kind}/{name}   remove                           superAdmin+
#
# Old field names: is_active = device-side signal (Device.signal_active), server_enabled = server-side block
# (Device.is_active), last_heartbeat = Device.last_seen, details = Device.state. Only hardware has a config.
# ============================================================

STALE_THRESHOLD_MINUTES = 5
HEALTH_VALUES = ("ok", "warning", "error", "killed")


class HeartbeatBody(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{'health': 'ok', 'details': {'uptime_s': 3600}}]})
    health: str                    # "ok", "warning", "error", "killed"
    details: Optional[dict] = None


class HardwareHeartbeatBody(HeartbeatBody):
    model_config = ConfigDict(json_schema_extra={"examples": [{'health': 'ok', 'details': {'uptime_s': 3600}, 'config': {'led': True}}]})
    config: Optional[dict] = None  # only sent when it changes


class CreateBody(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{'name': 'my-device'}]})
    name: str


class HardwareCreateBody(CreateBody):
    model_config = ConfigDict(json_schema_extra={"examples": [{'name': 'my-device', 'config': {'led': True}}]})
    config: Optional[dict] = None


class UpdateBody(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{'is_active': True, 'server_enabled': True}]})
    is_active: Optional[bool] = None       # device-side signal
    server_enabled: Optional[bool] = None  # server-side blocking


class HardwareUpdateBody(UpdateBody):
    model_config = ConfigDict(json_schema_extra={"examples": [{'is_active': True, 'server_enabled': True, 'config': {'led': True}}]})
    config: Optional[dict] = None          # replace config entirely


def _is_stale(last_seen: Optional[datetime]) -> bool:
    if last_seen is None:
        return True
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - last_seen).total_seconds() > STALE_THRESHOLD_MINUTES * 60


def _build(kind: str):
    label = kind.capitalize()
    has_config = kind == "hardware"
    heartbeat_body = HardwareHeartbeatBody if has_config else HeartbeatBody
    create_body = HardwareCreateBody if has_config else CreateBody
    update_body = HardwareUpdateBody if has_config else UpdateBody

    def entry(db: Session, name: str) -> Optional[Device]:
        return db.query(Device).filter(Device.type == kind, Device.name == name).first()

    def health_view(device: Device) -> dict:
        view = {
            "name": device.name,
            "health": device.health,
            "last_heartbeat": device.last_seen.isoformat() if device.last_seen else None,
            "stale": _is_stale(device.last_seen),
        }
        if has_config:
            view["config"] = device.config
        view.update({"details": device.state, "is_active": device.signal_active, "server_enabled": device.is_active})
        return view

    def settings_view(device: Device) -> dict:
        view = {"name": device.name, "health": device.health}
        if has_config:
            view["config"] = device.config
        view.update({"is_active": device.signal_active, "server_enabled": device.is_active})
        return view

    monitor = APIRouter(prefix=f"/{kind}", tags=[kind])
    settings = APIRouter(prefix=f"/{kind}")

    @monitor.get("", name=f"list_{kind}")
    def list_entries(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
        rows = db.query(Device).filter(Device.type == kind).order_by(Device.name).all()
        return [health_view(r) for r in rows]

    @monitor.get("/{name}", name=f"get_{kind}")
    def get_entry(name: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
        row = entry(db, name)
        if not row:
            raise HTTPException(status_code=404, detail=f"{label} '{name}' not found")
        if not row.is_active:
            raise HTTPException(status_code=503, detail=f"{label} '{name}' is disabled server-side")
        return health_view(row)

    @monitor.post("/{name}/heartbeat", name=f"{kind}_heartbeat")
    def push_heartbeat(name: str, body: heartbeat_body, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
        if body.health not in HEALTH_VALUES:
            raise HTTPException(status_code=400, detail='health must be "ok", "warning", "error", or "killed"')
        row = entry(db, name)
        if not row:
            raise HTTPException(status_code=404,
                                detail=f"{label} '{name}' not registered — add it via /settings/{kind} first")
        if not row.is_active:
            raise HTTPException(status_code=503, detail=f"{label} '{name}' is disabled server-side")
        row.health = body.health
        row.last_seen = datetime.now(timezone.utc).replace(tzinfo=None)
        if has_config and body.config is not None:
            row.config = body.config
        if body.details is not None:
            row.state = body.details
        db.commit()
        db.refresh(row)
        return health_view(row)

    @settings.get("", name=f"list_{kind}_settings")
    def list_settings(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
        rows = db.query(Device).filter(Device.type == kind).order_by(Device.name).all()
        return [settings_view(r) for r in rows]

    @settings.post("", name=f"create_{kind}")
    def create_entry(body: create_body, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
        name = body.name.strip().lower().replace(" ", "-")      # lowercase, spaces become hyphens
        if not name:
            raise HTTPException(status_code=400, detail="name is required")
        if not all(c.isalnum() or c in "-_" for c in name):
            raise HTTPException(status_code=400, detail="name may only contain letters, digits, hyphens, and underscores")
        if entry(db, name):
            raise HTTPException(status_code=409, detail=f"{label} '{name}' already exists")
        taken = {slug for (slug,) in db.query(Device.slug)}
        row = Device(slug=slugify(name, kind, taken), name=name, type=kind, expected_interval_s=LEGACY_INTERVAL_S,
                     config=getattr(body, "config", None))
        db.add(row)
        db.commit()
        db.refresh(row)
        return settings_view(row)

    @settings.put("/{name}", name=f"update_{kind}")
    def update_entry(name: str, body: update_body, db: Session = Depends(get_db),
                     super_admin: User = Depends(require_super_admin)):
        row = entry(db, name)
        if not row:
            raise HTTPException(status_code=404, detail=f"{label} '{name}' not found")
        if body.is_active is not None:
            row.signal_active = body.is_active
        if body.server_enabled is not None:
            row.is_active = body.server_enabled
        if has_config and body.config is not None:
            row.config = body.config
        db.commit()
        db.refresh(row)
        return settings_view(row)

    @settings.delete("/{name}", name=f"delete_{kind}")
    def delete_entry(name: str, db: Session = Depends(get_db), super_admin: User = Depends(require_super_admin)):
        row = entry(db, name)
        if not row:
            raise HTTPException(status_code=404, detail=f"{label} '{name}' not found")
        remove_device(db, row)
        return {"message": f"{label} '{name}' removed"}

    return monitor, settings


hardware_router, _hardware_settings = _build("hardware")
software_router, _software_settings = _build("software")

legacy_settings_router = APIRouter(prefix="/settings", tags=["settings"])
legacy_settings_router.include_router(_software_settings)
legacy_settings_router.include_router(_hardware_settings)
