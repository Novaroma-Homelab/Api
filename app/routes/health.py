# ============================================================
# IMPORTS
# ============================================================
from typing import Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import health
from app.deps import get_db
from app.models import User
from app.security import require_admin

# ============================================================
# ROUTER SETUP
# ============================================================
router = APIRouter(prefix="/health", tags=["health"])

# ============================================================
# ROUTE SCHEMA
# ============================================================
# GET /health             overall status only, no login: ok | degraded | down (HTTP 503 when down)
# GET /health/components  every part with its own state, restarts and last error   (admin)
#
# Parts: the database, supervised tasks, every upstream API, every registered device.
# States: up, degraded, down, recovering, disabled, unknown.
# Which parts are critical (their failure makes the whole status "down") comes from HEALTH_CRITICAL
# (comma separated, default "database"); any other part that is failing only makes it "degraded".
# ============================================================


class HealthOverall(BaseModel):
    """The state of the whole gateway."""
    model_config = ConfigDict(json_schema_extra={"examples": [{"status": "ok"}]})

    status: Literal["ok", "degraded", "down"] = Field(description="`down` when a critical part (by default the database) fails; "
                                                                  "`degraded` when any other part is failing.")


class Component(BaseModel):
    """One part of the gateway: the database, a background task, an upstream provider or a device."""
    model_config = ConfigDict(extra="allow", json_schema_extra={"examples": [{
        "name": "upstream:openweather", "kind": "upstream", "status": "up", "critical": False,
        "failures": 0, "recoveries": 0, "last_error": None, "last_ok": "2026-12-10T09:00:00Z", "retry_in_s": 0}]})

    name: str
    kind: Literal["database", "task", "upstream", "device"]
    status: str = Field(description="`up`, `degraded`, `down`, `recovering`, `disabled` or `unknown`.")
    critical: bool = Field(description="Whether its failure makes the whole gateway `down`.")
    last_error: Optional[str] = None
    last_ok: Optional[str] = None


class HealthComponents(BaseModel):
    """Every part with its own state, restarts and last error."""
    model_config = ConfigDict(json_schema_extra={"examples": [{"status": "ok", "components": [{
        "name": "database", "kind": "database", "status": "up", "critical": True,
        "consecutive_failures": 0, "last_error": None, "last_ok": "2026-12-10T09:00:00Z"}]}]})

    status: Literal["ok", "degraded", "down"]
    components: list[Component]


@router.get("", response_model=HealthOverall, responses={503: {"model": HealthOverall, "description": "The gateway is `down`."}})
def overall(db: Session = Depends(get_db)):
    status = health.compute_overall(health.collect_components(db))
    return JSONResponse({"status": status}, status_code=503 if status == "down" else 200)


@router.get("/components", response_model=HealthComponents)
def components(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    parts = health.collect_components(db)
    return {"status": health.compute_overall(parts), "components": parts}
