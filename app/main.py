import asyncio
from typing import Literal
import os
import sys
import httpx
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import APIRouter, FastAPI, Depends, HTTPException, Request
from fastapi.openapi.docs import get_swagger_ui_html, get_redoc_html
from fastapi.openapi.utils import get_openapi
from app.openapi_docs import apply as apply_openapi_docs
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from sqlalchemy.orm import Session

load_dotenv()

from app.db import Base, engine
from app.deps import get_db
from app.models import User, ApiConfig, RoleLimits
from app.config import load_all_api_configs, load_all_role_configs
from app.auth import hash_password, get_pepper, validate_jwt_secret
from app.notifications import notify_startup_error, notify_startup_success
from app.routes.settings import router as settings_router
from app.routes.weather import router as weather_router
from app.routes.geo import router as geo_router
from app.routes.telephone import router as telephone_router
from app.routes.nasa import router as nasa_router
from app.routes.library import router as library_router
from app.routes.email import router as email_router
from app.routes.legacy_devices import software_router, hardware_router, legacy_settings_router
from app.routes.auth import auth_router
from app.routes.v1 import required_roles, successor, v1_router
from app.openapi30 import to_openapi_30
from app.routes.rate_limits import router as rate_limits_router
from app.routes.pushcut import router as pushcut_router
from app.routes.devices import router as devices_router
from app.rate_limit import add_rate_limit_headers
from app.cors import allowed_origins
from app import health as part_health   # not 'health': the /health endpoint function below has that name
from app.errors import install_error_handlers
from app.migrations import ensure_columns, migrate_legacy_devices
from app.supervisor import Supervisor, database_watchdog
from app.routes.health import router as health_v1_router
from app.routes.Grade import router as grade_router

supervisor = Supervisor()
part_health.task_states = supervisor.states


@asynccontextmanager
async def lifespan(_app):
    # HEALTH_EXIT_AFTER_FAILURES=N (default 0 = off): exit after N failed database probes in a row so that
    # Docker's restart policy starts a fresh container.
    interval = float(os.environ.get("HEALTH_DB_INTERVAL_S", "15"))
    exit_after = int(os.environ.get("HEALTH_EXIT_AFTER_FAILURES", "0"))
    supervisor.start("database-watchdog", lambda: database_watchdog(
        part_health.probe_database, interval, exit_after, lambda: os._exit(1), asyncio.sleep, part_health.db_state))
    try:
        yield
    finally:
        await supervisor.stop()


app = FastAPI(
    lifespan=lifespan,
    title="API Gateway",
    description="Centralized API proxy with rate limiting for weather, geocoding, location, telephone directory, NASA space data, Open Library book services, and iOS automation (Pushcut) | © 2026 JestingDart4369",
    version="1.0.0",
    docs_url=None,
    redoc_url=None
)


install_error_handlers(app)
part_health.install_upstream_guard()


def initialize_server():
    """
    Initialize server: create tables, bootstrap admin, send startup notification.
    Sends email alert if initialization fails.
    """
    try:
        validate_jwt_secret()
        get_pepper()
        # Create tables
        Base.metadata.create_all(bind=engine)
        ensure_columns(engine)     # columns added to tables that an earlier release already created

        db = next(get_db())
        try:
            # Bootstrap Root user if needed
            username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME")
            password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD")

            if username and password:
                if db.query(User).count() == 0:
                    admin = User(
                        username=username.strip(),
                        password_hash=hash_password(password),
                        role="Root",
                        is_active=True,
                    )
                    db.add(admin)
                    db.commit()
                    print(f"[BOOTSTRAP] Created Root user: {username}")

            # Seed role_limits if empty (reads from .env via config.py)
            if db.query(RoleLimits).count() == 0:
                for role in load_all_role_configs():
                    db.add(RoleLimits(role_name=role["role_name"], max_calls_per_hour=role["max_calls_per_hour"], is_active=True))
                db.commit()
                print("[BOOTSTRAP] Seeded role_limits table")

            # Seed api_config if empty (reads from .env via config.py)
            if db.query(ApiConfig).count() == 0:
                for api in load_all_api_configs():
                    db.add(ApiConfig(api_name=api["name"], max_calls_per_hour=api["max_calls_per_hour"], is_active=api["enabled"]))
                db.commit()
                print("[BOOTSTRAP] Seeded api_config table")

            # Entries of the old software and hardware tables become devices (skipped when they already are).
            migrated = migrate_legacy_devices(db)
            if migrated:
                print(f"[BOOTSTRAP] Moved {migrated} software/hardware entries into devices")

        finally:
            db.close()

        # Send success notification
        notify_startup_success()
        print("[SERVER] API Gateway started successfully")

    except Exception as e:
        print(f"[CRITICAL] Server initialization failed: {type(e).__name__}")
        notify_startup_error(e)
        sys.exit(1)

# Initialize server on startup
initialize_server()

FONT_LINK = '<link href="https://fonts.googleapis.com/css2?family=Roboto:wght@400;600;700&display=swap" rel="stylesheet">'
ICON_LINK = '<link rel="icon" type="image/webp" href="/logo.webp">'

# Logo from the Nova Roma design system (header, favicon, ReDoc sidebar)
@app.get("/logo.webp", include_in_schema=False)
async def logo():
    return FileResponse(
        Path(__file__).parent / "static" / "nova-roma-logo-256.webp",
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )

def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    schema["info"]["x-logo"] = {"url": "/logo.webp", "altText": "Novaroma Logo", "backgroundColor": "#eee3c9"}
    roles = required_roles()
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            if (method, path) in roles:
                operation["x-required-role"] = roles[(method, path)]       # shown on /endpoints
            if operation.get("deprecated"):
                operation["x-successor"] = successor(path, method)
    apply_openapi_docs(schema, successor)      # parameter examples, pass-through answers, error answers
    app.openapi_schema = schema
    return schema

app.openapi = custom_openapi

# The season is a visitor setting (Standard by default, never picked by the month). All pages read the same `season`
# cookie, which the homepage and /endpoints set; this script applies it before the first paint and names it.
SEASON_JS = """
var NOVAROMA_SEASONS = {fruehling: 'Frühling', sommer: 'Sommer', herbst: 'Herbst', winter: 'Winter'};
function novaromaSeason() {
    var match = document.cookie.match(/(?:^|;\\s*)season=([^;]*)/);
    var key = match && NOVAROMA_SEASONS.hasOwnProperty(match[1]) ? match[1] : 'standard';
    return [key, key === 'standard' ? 'Standard' : NOVAROMA_SEASONS[key]];
}
"""

SEASON_BOOT = '<script>' + SEASON_JS + (
    "var s = novaromaSeason(); if (s[0] !== 'standard') document.documentElement.setAttribute('data-season', s[0]);</script>"
)

def docs_header(current: str, skip_target: str) -> str:
    """The site header shared by /docs and /redoc: skip link, logo, navigation, Main Site pill, season line."""
    def link(href: str, label: str) -> str:
        mark = ' aria-current="page"' if href == current else ""
        return f'<a href="{href}"{mark}>{label}</a>'
    return (
        f'<a class="nr-skip" href="#{skip_target}">Skip to the API documentation</a>'
        '<header class="nr-header">'
        '<a href="/"><img src="/logo.webp" alt="Novaroma Logo" width="48" height="48"></a>'
        '<div><div class="nr-title">Novaroma-Homelab</div><div class="nr-sub">API Docs</div></div>'
        '<nav class="nr-nav" aria-label="Pages">'
        + link("/", "Overview") + link("/endpoints", "Endpoints") + link("/docs", "Swagger UI") + link("/redoc", "ReDoc")
        + '<a class="nr-main-site" href="https://novaroma-homelab.uk" target="_blank" rel="noopener">Main Site</a>'
        '</nav></header>'
        '<p class="nr-appearance">Season: <span id="nr-season"></span>. <a href="/#appearance">Change it on the homepage</a>.</p>'
        '<script>document.getElementById("nr-season").textContent = novaromaSeason()[1];</script>'
    )

# Swagger UI / ReDoc with the Nova Roma design system
@app.get("/docs", response_class=HTMLResponse, include_in_schema=False)
async def swagger_docs():
    css = (Path(__file__).parent / "templates" / "swagger-novaroma.css").read_text(encoding="utf-8")
    page = get_swagger_ui_html(openapi_url=app.openapi_url, title="Novaroma API Gateway - Docs").body.decode()
    page = page.replace("</head>", f"{ICON_LINK}{FONT_LINK}{SEASON_BOOT}<style>{css}</style></head>", 1)
    return page.replace("<body>", "<body>" + docs_header("/docs", "swagger-ui"), 1)

REDOC_JS = "<script>" + r"""
(function () {
    var s = novaromaSeason()[0];
    var dark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    var light = {
        standard: ['#f6f7fb', '#7e6e56'], fruehling: ['#fbf3f6', '#8e6271'], sommer: ['#fdf8ea', '#836e42'],
        herbst: ['#f8f0e6', '#85664c'], winter: ['#f1f5fa', '#5c7084']
    };
    var night = {
        standard: ['#1b0e0f', '#b7a68b'], fruehling: ['#1f0f14', '#cfa6b6'], sommer: ['#1d1608', '#cdb67e'],
        herbst: ['#1d1109', '#cfa883'], winter: ['#0e1620', '#9db6cc']
    };
    var p = (dark ? night : light)[s];
    var main = dark ? '#eee3c9' : '#5e282c';
    var text = dark ? '#fff8ea' : '#190607';
    var accent = dark ? '#6e3338' : '#eee3c9';
    var font = 'Roboto, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    var theme = {
        typography: { fontFamily: font, headings: { fontFamily: font }, code: { fontFamily: 'monospace' } },
        colors: { primary: { main: main }, text: { primary: text, secondary: p[1] } },
        sidebar: { backgroundColor: accent, textColor: text },
        rightPanel: { backgroundColor: dark ? '#120808' : '#5e282c', textColor: '#eee3c9' }
    };
    document.querySelector('redoc').setAttribute('theme', JSON.stringify(theme));
    var css = document.createElement('style');
    css.textContent = 'body{background:' + p[0] + ';margin:0}.api-content{background:' + p[0] + '}';
    document.head.appendChild(css);
    document.getElementById('nr-season').textContent = novaromaSeason()[1];
})();
</script>"""

@app.get("/redoc", response_class=HTMLResponse, include_in_schema=False)
async def redoc_docs():
    css = (Path(__file__).parent / "templates" / "swagger-novaroma.css").read_text(encoding="utf-8")
    page = get_redoc_html(openapi_url=app.openapi_url, title="Novaroma API Gateway - ReDoc").body.decode()
    page = page.replace("</head>", f"{ICON_LINK}{FONT_LINK}{SEASON_BOOT}<style>{css}</style></head>", 1)
    page = page.replace("<body>", "<body>" + docs_header("/redoc", "redoc-content"), 1)
    page = page.replace("<redoc ", '<redoc id="redoc-content" tabindex="-1" ', 1)
    return page.replace("</redoc>", f"</redoc>{REDOC_JS}", 1)

# ============================================================
# SEARCH ENGINES: only the homepage and the documentation are indexable
# ============================================================
SITE_URL = os.environ.get("SITE_URL", "https://api.novaroma-homelab.uk").rstrip("/")
INDEXABLE_PATHS = {"/", "/docs", "/redoc", "/endpoints"}
NON_INDEXED_FILES = {"/robots.txt", "/sitemap.xml"}

@app.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
async def robots_txt():
    # Crawling stays allowed so Google can see the noindex header on API paths
    # and drop them; blocking them here would keep already-indexed URLs listed.
    return f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n"

@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml():
    urls = "".join(f"<url><loc>{SITE_URL}{path}</loc></url>" for path in ("/", "/docs", "/redoc", "/endpoints"))
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    return Response(content=xml, media_type="application/xml")

async def add_noindex_header(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path not in INDEXABLE_PATHS and path not in NON_INDEXED_FILES:
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response

#The main Page
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def root():
    """Serve the homepage of the api"""
    template_path = Path(__file__).parent / "templates" / "index.html"
    with open(template_path, "r", encoding="utf-8") as f:
        return f.read()

health_router = APIRouter()

# Public, interactive tree of every endpoint (reads /openapi.json in the browser)
@app.get("/endpoints", response_class=HTMLResponse, include_in_schema=False)
async def endpoints_page():
    return (Path(__file__).parent / "templates" / "endpoints.html").read_text(encoding="utf-8")

# The same API description as OpenAPI 3.0.3, for tools that only read 3.0 (Cloudflare API Shield schema validation).
# ?scope=v1 leaves out the deprecated unversioned paths.
_openapi30_cache: dict = {}

@app.get("/openapi-3.0.json", include_in_schema=False)
async def openapi_30(scope: Literal["all", "v1"] = "all"):
    spec = app.openapi()
    cached = _openapi30_cache.get(scope)
    if not cached or cached[0] is not spec:
        cached = (spec, to_openapi_30(spec, only_v1=scope == "v1", server=SITE_URL))
        _openapi30_cache[scope] = cached
    return JSONResponse(cached[1])

#check if the Server is up
@health_router.get("/health")
def health():
    """Show if service is up"""
    return {"ok": True}

# ============================================================
# LEGACY PATHS: deprecated in favour of /v1 (RFC 9745 Deprecation header, RFC 5829 successor link)
# ============================================================
DEPRECATED_SINCE = 1796342400  # 2026-12-04T00:00:00Z
LEGACY_SUCCESSORS = {
    "/settings/software": "/v1/devices", "/settings/hardware": "/v1/devices",
    "/software": "/v1/devices", "/hardware": "/v1/devices",
    "/settings/users": "/v1/users", "/settings/apis": "/v1/apis", "/settings/roles": "/v1/roles",
    "/auth": "/v1/auth/tokens", "/weather": "/v1/weather/current", "/geo": "/v1/locations",
    "/telephone": "/v1/telephone/entries", "/email": "/v1/emails",
}
LEGACY_API_PREFIXES = ("/settings/software", "/settings/hardware", "/settings/users", "/settings/apis",
                       "/settings/roles", "/auth", "/settings", "/weather", "/geo", "/telephone", "/nasa", "/library",
                       "/email", "/pushcut", "/software", "/hardware", "/rate-limits", "/grade")

async def add_deprecation_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    for prefix in LEGACY_API_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            response.headers["Deprecation"] = f"@{DEPRECATED_SINCE}"
            response.headers["Link"] = f'<{LEGACY_SUCCESSORS.get(prefix, "/v1" + prefix)}>; rel="successor-version"'
            break
    return response

# ============================================================
# MIDDLEWARE
# ============================================================
app.middleware("http")(add_rate_limit_headers)
app.middleware("http")(add_noindex_header)
app.middleware("http")(add_deprecation_headers)

# Added last so it is the outermost layer and answers preflight requests before anything else.
# Auth is a Bearer header (no cookies), so credentials stay disabled.
_cors_origins = allowed_origins()
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"],
        max_age=600,
    )

# ============================================================
# ROUTERS
# ============================================================
API_ROUTERS = [settings_router, weather_router, geo_router, telephone_router, nasa_router, library_router,
               email_router, pushcut_router, rate_limits_router,
               grade_router, auth_router]

# Unversioned paths: unchanged and deprecated. The /v1 names of the same handlers are in app/routes/v1.py.
for _router in API_ROUTERS:
    app.include_router(_router, deprecated=True)
app.include_router(v1_router)

# /software, /hardware and /settings/software|hardware are now devices: unversioned paths only, see /v1/devices.
for _router in (software_router, hardware_router, legacy_settings_router):
    app.include_router(_router, deprecated=True)

app.include_router(health_router)   # legacy liveness: always {"ok": true}
app.include_router(health_v1_router, prefix="/v1")

# New endpoints exist only under /v1; there is no legacy alias for them.
app.include_router(devices_router, prefix="/v1")
