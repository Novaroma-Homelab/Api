# ============================================================
# IMPORTS
# ============================================================
from fastapi import APIRouter, Depends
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


@router.get("")
def overall(db: Session = Depends(get_db)):
    status = health.compute_overall(health.collect_components(db))
    return JSONResponse({"status": status}, status_code=503 if status == "down" else 200)


@router.get("/components")
def components(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    parts = health.collect_components(db)
    return {"status": health.compute_overall(parts), "components": parts}
