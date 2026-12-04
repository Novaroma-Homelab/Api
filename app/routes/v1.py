"""The /v1 API surface.

Resource names follow one set of rules: nouns, plural collections, lowercase kebab-case, hierarchy for
relationships, no verbs in paths (tests/test_v1_names.py checks them). The handlers are the same ones the unversioned
paths use; this module only gives them their /v1 names, so there is one implementation and one set of rules.
Everything not listed in RENAMES keeps its path under /v1. The unversioned paths are unchanged and deprecated.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.deps import get_db
from app.models import User
from app.routes import Grade, email, geo, library, nasa, pushcut, rate_limits, telephone, weather
from app.routes.auth import auth_router
from app.routes.settings import apis, roles, users
from app.security import require_admin

# unversioned path -> path under /v1
RENAMES = {
    "/auth/login": "/auth/tokens",
    "/weather": "/weather/current",
    "/weather/forecast/hourly": "/weather/forecasts/hourly",
    "/weather/forecast/daily": "/weather/forecasts/daily",
    "/geo/geocode": "/locations",
    "/geo/ip": "/locations/by-ip",
    "/telephone/search": "/telephone/entries",
    "/nasa/epic/{collection}": "/nasa/epic/{collection}/images",
    "/nasa/epic/{collection}/available": "/nasa/epic/{collection}/dates",
    "/email/send": "/emails",
    "/email/send-simple": "/emails/to-users",
    "/pushcut/execute": "/pushcut/executions",
    "/pushcut/notifications/{notificationName}": "/pushcut/notifications/{notificationName}/deliveries",
    "/rate-limits/all": "/rate-limits",
}
# /settings/<x> becomes /<x>
SETTINGS_FAMILIES = {"/settings/users": "/users", "/settings/apis": "/apis", "/settings/roles": "/roles"}
# Operations that create something answer 201 in /v1 (the unversioned paths keep 200).
CREATED = {("POST", "/auth/tokens"), ("POST", "/users"), ("POST", "/emails"), ("POST", "/emails/to-users"),
           ("POST", "/pushcut/subscriptions")}
# Replaced by PUT /users/{user_id}/active.
REPLACED = {("POST", "/settings/users/{user_id}/enable"), ("POST", "/settings/users/{user_id}/disable")}


def v1_path(path: str) -> str:
    """The /v1 path (without the /v1 prefix) of an unversioned path."""
    if path in RENAMES:
        return RENAMES[path]
    for old, new in SETTINGS_FAMILIES.items():
        if path == old or path.startswith(old + "/"):
            return new + path[len(old):]
    return path


def _clone(target: APIRouter, source: APIRouter, base: str = "", tags=None) -> None:
    for route in source.routes:
        legacy = base + route.path
        if any((method, legacy) in REPLACED for method in route.methods):
            continue
        path = v1_path(legacy)
        created = any((method, path) in CREATED for method in route.methods)
        target.add_api_route(
            path, route.endpoint, methods=route.methods, name=route.name,
            response_model=route.response_model, status_code=201 if created else route.status_code,
            tags=tags or route.tags, dependencies=route.dependencies, summary=route.summary,
            description=route.description, response_description=route.response_description,
            responses=route.responses, deprecated=route.deprecated, operation_id=route.operation_id,
            response_class=route.response_class, include_in_schema=route.include_in_schema)


class ActiveBody(BaseModel):
    is_active: bool


def set_user_active(user_id: int, body: ActiveBody, db: Session = Depends(get_db),
                    admin: User = Depends(require_admin)):
    """Switch a user on or off. Same rules as before: not yourself, not above your own role."""
    switch = users.enable_user if body.is_active else users.disable_user
    return switch(user_id=user_id, db=db, admin=admin)


v1_router = APIRouter(prefix="/v1")
for _source in (auth_router, weather.router, geo.router, telephone.router, nasa.router, library.router,
                email.router, pushcut.router, rate_limits.router, Grade.router):
    _clone(v1_router, _source)
for _name, _source in (("users", users.router), ("apis", apis.router), ("roles", roles.router)):
    _clone(v1_router, _source, base="/settings", tags=[_name])
v1_router.add_api_route("/users/{user_id}/active", set_user_active, methods=["PUT"], tags=["users"],
                        name="set_user_active")
