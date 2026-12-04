from fastapi import APIRouter
from app.routes.settings import users, apis, roles

# Users, API limits and role limits. The old /settings/software and /settings/hardware live in
# app.routes.legacy_devices (unversioned paths only).
router = APIRouter(prefix="/settings", tags=["settings"])
router.include_router(users.router)
router.include_router(apis.router)
router.include_router(roles.router)
