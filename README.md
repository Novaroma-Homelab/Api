# API Gateway

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![Python](https://img.shields.io/badge/Python-3.12+-blue.svg)](https://www.python.org)
[![Docker](https://img.shields.io/badge/Docker-Ready-blue.svg)](https://www.docker.com)

**Centralized API Gateway for Weather, Geocoding, Location, Email, Telephone Directory, NASA Space Data, Open Library Book Services, and Software & Hardware Health Monitoring**

A production-ready FastAPI gateway with 4-level role-based access control and comprehensive rate limiting that proxies external APIs while handling authentication server-side. All provider API keys are stored securely on the server — clients never see them.

🌐 **[Live Documentation](https://api.novaroma-homelab.uk)** | 📚 **[API Docs](https://api.novaroma-homelab.uk/docs)** | 🎯 **[Wiki](../../wiki)**

---

## ✨ Features

- 🔐 **JWT Authentication** - Secure token-based access with 1-hour expiration
- 👥 **4-Level RBAC** - user → admin → superAdmin → Root with fine-grained permissions
- ⚡ **Rate Limiting** - Per-user (role-based) and per-API quotas, live-editable via admin endpoints
- 🌦️ **Weather API** - Current weather, hourly & daily forecasts (OpenWeather)
- 📍 **Location Services** - Geocoding (Geoapify) & IP geolocation (IPRegistry)
- 📞 **Telephone Directory** - Swiss telephone search (search.ch)
- 🚀 **NASA APIs** - Astronomy Picture of the Day & Earth satellite imagery (EPIC)
- 📚 **Open Library** - Book search, details, covers, authors, subjects, and Internet Archive S3
- 📧 **Email Service** - Send emails via Resend with simplified addressing
- 💻 **Software Health** - Push-based health monitoring: your apps call in their own status
- 🖥️ **Hardware Health** - Same as above, plus free-form config per device (IP, firmware, etc.)
- 🔔 **Server Notifications** - Automatic email alerts for errors and startup events
- 🔒 **Input Validation** - Comprehensive security validation on all endpoints
- 📝 **Audit Logging** - All user actions logged for security monitoring
- ⚙️ **Live Settings** - Toggle APIs, adjust rate limits, manage users — no restart needed
- 🐳 **Docker Ready** - Complete containerization with Docker Compose
- ☁️ **Cloudflare Tunnel** - Secure public access without port forwarding
- 📊 **Auto Documentation** - Interactive API docs with Swagger UI & ReDoc
- 🌳 **Endpoint Tree** - Public page at `/endpoints`: every endpoint as a tree you can search, filter and select
- 🗄️ **SQLite Database** - Lightweight user and config management with SQLAlchemy ORM

---

## 🚀 Quick Start

### Prerequisites

- Docker & Docker Compose
- Cloudflare account (for public access)
- API keys:
  - OpenWeather (weather and forecasts)
  - Geoapify (geocoding)
  - IPRegistry (IP geolocation)
  - Resend (email service)
  - search.ch (Swiss telephone directory, optional)
  - NASA (space data, free tier available)
  - Internet Archive S3 (Open Library covers, optional)

### Installation

1. **Clone the repository**
   ```bash
   git clone https://github.com/JestingDart4369/ApiServer_Novaroma.git
   cd ApiServer_Novaroma
   ```

2. **Configure environment**
   ```bash
   cp .env.example .env
   # Edit .env and fill in your API keys and credentials
   ```

3. **Start the gateway**
   ```bash
   docker compose up -d --build
   ```

4. **Verify it's running**
   ```bash
   curl http://localhost:8080/health
   # Should return: {"ok": true}
   ```

5. **Access documentation**
   - Homepage: http://localhost:8080
   - API Docs: http://localhost:8080/docs
   - ReDoc: http://localhost:8080/redoc

---

## 🔧 Configuration

### Environment Variables

Copy `.env.example` to `.env` and configure. All API keys follow a consistent pattern: `{PREFIX}_KEY`, `{PREFIX}_ENABLED`, `{PREFIX}_MAX_CALLS`.

#### Core
| Variable | Description | Required |
|----------|-------------|----------|
| `JWT_SECRET` | Independent random signing secret, at least 32 bytes | ✅ |
| `PASSWORD_PEPPER` or `PASSWORD_PEPPER_FILE` | Independent random password pepper, at least 32 bytes; configure exactly one source, keep outside Git and back up separately from the DB | ✅ |
| `BOOTSTRAP_ADMIN_USERNAME` | Initial Root user username (first run only) | ✅ |
| `BOOTSTRAP_ADMIN_PASSWORD` | Initial Root user password (first run only) | ✅ |

#### API Keys & Settings
| Prefix | Service | Notes |
|--------|---------|-------|
| `OPENWEATHER` | Weather + forecasts | Required |
| `GEOAPIFY` | Geocoding | Required |
| `IPREGISTRY` | IP geolocation | Required |
| `RESEND` | Email sending | Required |
| `TELEPHONE` | Swiss telephone directory | Optional |
| `NASA` | APOD + EPIC satellite images | Free tier available |
| `OPENLIBRARY` | Books + Internet Archive S3 | Also needs `OPENLIBRARY_SECRET` |

#### Role Rate Limits
| Variable | Default | Role |
|----------|---------|------|
| `ROLE_USER_MAX_CALLS` | 1000 | user |
| `ROLE_ADMIN_MAX_CALLS` | 2000 | admin |
| `ROLE_SUPERADMIN_MAX_CALLS` | 5000 | superAdmin |
| `ROLE_ROOT_MAX_CALLS` | 10000 | Root |

#### Email & Deployment
| Variable | Description | Required |
|----------|-------------|----------|
| `DEFAULT_FROM_EMAIL` | Default sender for client emails | ✅ |
| `SERVER_FROM_EMAIL` | Sender for server alert emails | ✅ |
| `ADMIN_EMAIL` | Receives server alerts | ✅ |
| `EMAIL_DOMAIN` | Domain for recipients in `/email/send-simple` | ✅ |
| `SENDER_DOMAIN` | Verified domain for senders (must be verified in Resend) | ✅ |
| `CLOUDFLARE_TUNNEL_TOKEN` | Cloudflare Tunnel token | Optional |
| `DB_URL` | SQLAlchemy DB URL (defaults to `./data/gateway.db`) | Optional |
| `CORS_ALLOWED_ORIGINS` | Comma-separated exact origins allowed to call the API from a browser. Default: `https://novaroma-homelab.uk,https://svenja.novaroma-homelab.uk,https://discobox.novaroma-homelab.uk`. No wildcards or paths; set empty to disable CORS. Only `GET`, `POST` and `OPTIONS` are allowed cross-origin, credentials (cookies) are never sent | Optional |

**⚠️ NEVER commit `.env` to Git!** It's already in `.gitignore`.

---

## 📖 Usage

### Authentication

In **Swagger UI** (`/docs`) press **Authorize**, enter your username and password and press Authorize again: the token is fetched and sent with every request you try. The login request and answer have schemas (`LoginRequest`, `TokenResponse`); wrong fields answer `422`, wrong credentials `401`, too many attempts `429`.

Get an access token:

```bash
curl -X POST http://localhost:8080/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"your-username","password":"your-password"}'
```

Response:
```json
{
  "access_token": "eyJ0eXAiOiJKV1QiLCJhbGc...",
  "token_type": "bearer"
}
```

### Making Authenticated Requests

Use the token in the `Authorization` header:

```bash
curl "http://localhost:8080/weather?city=London" \
  -H "Authorization: Bearer YOUR_TOKEN"
```

### API versioning and resource names

The current API lives under `/v1`. Its names follow fixed rules: nouns, plural collections, lowercase kebab-case, hierarchy for relationships, no verbs in paths (`tests/test_v1_names.py` checks them), and operations that create something answer `201`. The paths in the endpoint list below are the **unversioned** ones. They still work unchanged but are **deprecated**: they answer with `Deprecation` and `Link: <...>; rel="successor-version"` headers, and OpenAPI marks them deprecated. The `/v1` handlers are the same code; only the names differ:

| Unversioned (deprecated) | `/v1` |
|---|---|
| `POST /auth/login` | `POST /v1/auth/tokens` (201) |
| (new in `/v1`) | `POST /v1/auth/oauth2/tokens`: the same login as a form (OAuth2 password flow), answers 200. It is what the Authorize button in Swagger UI calls |
| `/settings/users`, `/settings/users/{id}` | `/v1/users`, `/v1/users/{user_id}` (create answers 201) |
| `POST /settings/users/{id}/enable` and `/disable` | `PUT /v1/users/{user_id}/active` with `{"is_active": true \| false}` |
| `/settings/apis`, `/settings/roles` | `/v1/apis`, `/v1/roles` |
| `GET /rate-limits/all` | `GET /v1/rate-limits` (`/rate-limits/me` and `/rate-limits/apis` keep their names) |
| `GET /weather`, `/weather/forecast/hourly`, `/weather/forecast/daily` | `GET /v1/weather/current`, `/v1/weather/forecasts/hourly`, `/v1/weather/forecasts/daily` |
| `GET /geo/geocode`, `GET /geo/ip` | `GET /v1/locations`, `GET /v1/locations/by-ip` |
| `GET /telephone/search` | `GET /v1/telephone/entries` |
| `GET /nasa/epic/{collection}`, `.../available` | `GET /v1/nasa/epic/{collection}/images`, `.../dates` |
| `POST /email/send`, `/email/send-simple` | `POST /v1/emails`, `POST /v1/emails/to-users` (201) |
| `POST /pushcut/execute`, `POST /pushcut/notifications/{name}` | `POST /v1/pushcut/executions`, `POST /v1/pushcut/notifications/{name}/deliveries` |
| `/software`, `/hardware`, `/settings/software`, `/settings/hardware` | `/v1/devices` (types `software` and `hardware`) |

Everything else (`/library/...`, `/grade/...`, `/nasa/apod`, `/pushcut/devices|notifications|subscriptions`, `/health`) keeps its path under `/v1`; `POST /v1/pushcut/subscriptions` answers 201. The device protocol endpoint `POST /v1/devices/{slug}/sync` keeps its name on purpose. Errors on `/v1` use [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) `application/problem+json` (`type`, `title`, `status`, `detail`); unversioned paths keep their old `{"detail": ...}` bodies. `/health` stays available at both paths, but `/v1/health` returns `{"status": ...}` (see Health below).

### API Endpoints

**Authentication**
- `POST /auth/login` - Get JWT access token

**Weather** (OpenWeather)
- `GET /weather?city=London` - Current weather
- `GET /weather/forecast/hourly?lat=51.5074&lon=-0.1278` - 48-hour forecast
- `GET /weather/forecast/daily?lat=51.5074&lon=-0.1278&cnt=7` - 7-day forecast

**Location**
- `GET /geo/geocode?text=London` - Convert city to coordinates (Geoapify)
- `GET /geo/ip` - Get location from your IP (IPRegistry)

**Telephone Directory**
- `GET /telephone/search?was=name&wo=city` - Swiss telephone search (search.ch)

**NASA**
- `GET /nasa/apod` - Astronomy Picture of the Day
- `GET /nasa/epic/{collection}` - Earth satellite images (natural or enhanced)
- `GET /nasa/epic/{collection}/available` - Available EPIC dates

**Library** (Open Library + Internet Archive)
- `GET /library/search?q=query` - Search books, authors, works
- `GET /library/books?bibkeys=ISBN:...` - Get book details
- `GET /library/covers/{type}/{id}` - Get book covers
- `GET /library/works/{work_id}` - Get work information
- `GET /library/authors/{id}` - Get author information
- `GET /library/subjects/{subject}` - Get books by subject
- `GET /library/archive/*` - Internet Archive S3 API

**Email**
- `POST /email/send` - Send email (full control over sender/recipients)
- `POST /email/send-simple` - Send email (domain pre-configured, simplified)

> `/software`, `/hardware` and `/settings/software|hardware` are deprecated aliases: their entries are now devices (see Devices below), and the old endpoints behave exactly as before.

**Software Health**
- `GET /software` - List all registered software with health status
- `GET /software/{name}` - Health for one software (includes `stale` flag if no heartbeat in 5 min)
- `POST /software/{name}/heartbeat` - Software pushes `{"health":"ok","details":{...}}`

**Hardware Health**
- `GET /hardware` - List all registered hardware with health + config
- `GET /hardware/{name}` - Health + config for one device (includes `stale` flag)
- `POST /hardware/{name}/heartbeat` - Device pushes `{"health":"ok","config":{...},"details":{...}}`

**Rate Limits**
- `GET /rate-limits/me` - Your current rate limit status
- `GET /rate-limits/apis` - All API quota statuses
- `GET /rate-limits/all` - Full rate limit overview (admin+)

**Settings** (admin+ unless noted)
- `GET /settings/users` - List all users
- `POST /settings/users` - Create user
- `POST /settings/users/{id}/enable` - Enable user
- `POST /settings/users/{id}/disable` - Disable user
- `PUT /settings/users/{id}` - Change role/password (superAdmin+)
- `DELETE /settings/users/{id}` - Delete user (Root only)
- `GET /settings/apis` - List all API configs
- `GET /settings/apis/{name}` - Get single API config
- `PUT /settings/apis/{name}` - Toggle API / change limit (superAdmin+)
- `GET /settings/roles` - List all role limits
- `PUT /settings/roles/{role}` - Change role limit (Root only)
- `GET /settings/software` - List all software entries
- `POST /settings/software` - Register new software (admin+)
- `PUT /settings/software/{name}` - Enable / disable (superAdmin+)
- `DELETE /settings/software/{name}` - Remove software (superAdmin+)
- `GET /settings/hardware` - List all hardware entries
- `POST /settings/hardware` - Register new device + optional config (admin+)
- `PUT /settings/hardware/{name}` - Update config / enable / disable (superAdmin+)
- `DELETE /settings/hardware/{name}` - Remove device (superAdmin+)

Full interactive documentation: https://api.novaroma-homelab.uk/docs

---

## 👥 Role-Based Access Control

| Role | Proxy APIs | User Management | API/Role Settings | Software & Hardware |
|------|-----------|-----------------|-------------------|---------------------|
| `user` | ✅ | ❌ | ❌ | Read health only |
| `admin` | ✅ | Create, list, enable/disable | View only | Register new entries |
| `superAdmin` | ✅ | All of above + change role/password | Toggle APIs, adjust limits | Update config, enable/disable, delete |
| `Root` | ✅ | All of above + delete users | All of above + change role limits | All of above |

The first user created at bootstrap is automatically assigned the `Root` role.

---

## 🌳 Endpoint tree

`/endpoints` is a public page (no login) that shows every endpoint as a tree built from `/openapi.json`: `v1` first, grouped by resource, with the method pills of each node. Select a node (click, or arrow keys and Enter) to see its operations: who may call it (public, any logged-in user, admin, superAdmin, Root, or a device token), parameters, request body fields, responses, a link into Swagger UI and, for deprecated paths, what to use instead. Search matches path, summary and description; the method buttons keep only branches that have that method; the checkbox adds the unversioned paths. A selection is a link: `/endpoints#/v1/devices/{slug}/sync`. The page follows the Nova Roma theme, seasons and dark mode, and works with the keyboard and screen readers.

The roles and replacements come from the OpenAPI document (`x-required-role` on every `/v1` operation, derived from each route's dependencies, and `x-successor` on deprecated ones), so they cannot drift from the code. The page tests run in jsdom: `make js-deps` once (needs Node), then `make test`; without Node that one test is skipped, CI runs it.

## 🎛️ Discobox website control page

`site/discobox/control.html` is a drop-in page for the Discobox website (GitHub Pages): log in with an API account, see what the Discobox is doing and press start, stop, previous, next, quieter and louder; Root gets a console, admins the recent commands. It calls only `/v1/auth/tokens`, `/v1/devices/discobox/state` and `/v1/devices/discobox/commands`. Install notes, what the API side needs and the safety rules are in `site/discobox/README.md`. `scripts/fake_discobox.py` is a simulated Discobox (it speaks the real sync protocol) for developing the page and the firmware without the board.

## 🩺 Health per part (`/v1` only)

Every part has its own state (`up`, `degraded`, `down`, `recovering`, `disabled`, `unknown`) and the overall status is derived from them. `GET /v1/health` is public and returns only `{"status": "ok" | "degraded" | "down"}` (HTTP 503 when `down`), so uptime monitors work without leaking details. `GET /v1/health/components` (admin) lists every part with its restarts and last error. The old `GET /health` stays a plain liveness check, and the Docker image has a `HEALTHCHECK` on it.

| Part | How its state is known | How it recovers |
|---|---|---|
| `database` | a live `SELECT 1` | optional exit so Docker restarts the container (see below) |
| `task:database-watchdog` | the task supervisor | restarted with a growing delay (1 s, 2 s, ... 60 s) |
| `upstream:<api>` (weather, nasa, ...) | how the upstream really answers: a 5xx or network error counts against it, a 4xx does not | after 5 failures in a row its circuit breaker opens: calls fail fast with `503` and `Retry-After`, then one probe goes through after a cooldown that doubles (30 s up to 5 min) |
| `device:<slug>` | `last_seen` against three missed intervals, then its own reported health (`warning` is degraded, `error` and `killed` are down) | the device resets itself (hardware watchdog); the server reports it |

Email (`resend`) does not go through the shared HTTP client, so it shows `unknown`. A failing part only makes the overall status `degraded`, unless it is critical.

| Variable | Default | Meaning |
|---|---|---|
| `HEALTH_CRITICAL` | `database` | comma-separated parts whose failure makes the whole status `down` (`database`, `upstream:nasa`, `device:discobox`, ...) |
| `HEALTH_DB_INTERVAL_S` | `15` | seconds between database probes |
| `HEALTH_EXIT_AFTER_FAILURES` | `0` (off) | exit after this many failed probes in a row, so `restart: unless-stopped` starts a fresh container |

## 🔌 Devices (`/v1` only)

A device is anything that calls in with its own token: a box such as the Discobox, a phone app, or a service. Each has a type that decides which commands it accepts (`discobox`: `start stop next prev louder quieter`, plus `console` for Root; `generic`: none, it only reports). Devices never open a port: they push their state and fetch queued commands.

| Who | Call | What |
|---|---|---|
| admin | `POST /v1/devices` | register `{slug, name, type, expected_interval_s}`; types are `discobox`, `generic`, `hardware`, `software` |
| admin | `PATCH /v1/devices/{slug}` | rename or change `expected_interval_s`. Super admin only: `is_active` (server-side block, the device is refused), `signal_active` (stop signal the device reads in its sync answer) and `config` |
| super admin | `DELETE /v1/devices/{slug}` | remove the device with its commands and grants |
| admin | `POST /v1/devices/{slug}/tokens` | issue or rotate the device token (201, shown once, only a hash is stored); `DELETE` revokes it |
| admin | `PUT /v1/devices/{slug}/grants/{user_id}` | give a user `read`, `control` or `none` |
| user | `GET /v1/devices?type=`, `GET /v1/devices/{slug}` | list the devices you may read (optionally one type), or read one; `config` is shown to admins only |
| user | `GET /v1/devices/{slug}/state` | last state, `online`, `age_s` (needs read) |
| user | `POST /v1/devices/{slug}/commands` | queue `{action, params?}` (needs control); `GET .../commands/{id}` shows its status |
| admin | `GET /v1/devices/{slug}/commands` | the command log, newest first: who sent what, when, params and result. `?limit` (1-100, default 50), `?before_id` (cursor, use `next_before_id` from the answer), `?status`, `?action` |
| device | `POST /v1/devices/{slug}/sync` | send `{state?, health?, config?, results?}`, get `{commands, next_sync_s, active, config?}` |

Control implies read, and admins hold every device permission. Queued commands expire after 30 seconds and are delivered at most once, so a command sent while the device is offline never runs late. A command's status is `pending`, `delivered`, `done`, `failed`, `expired` (nobody fetched it in time) or `unconfirmed` (delivered, but no result came back within 5 minutes, so it may or may not have run; a late result still updates it). The reply tells the device how long to wait: 2 seconds while someone is watching or sending commands, otherwise its `expected_interval_s`. A device counts as offline after three missed intervals.

**Software and hardware.** The types `hardware` and `software` take no commands. They report a `health` (`ok`, `warning`, `error` or `killed`; leaving it out means `ok`) and may keep a `config` (up to 2 KB); `active` in the sync answer is the stop signal, and a device's own health report decides its part status in `/v1/health/components`. Entries of the old software and hardware tables are copied into devices on startup: the slug is made from the name (`my_pi` becomes `my-pi`, clashes get `-2`), the old name is kept, and the old five-minute stale limit is kept as a 100-second interval. The old tables stay in the database untouched, but changes made after the move are not written back, so going back to an older release loses them. Issue a token for a moved entry to let it use `/sync` instead of logging in as a user.

```bash
# device side (token from POST /v1/devices/discobox/tokens)
curl -X POST https://api.novaroma-homelab.uk/v1/devices/discobox/sync \
  -H "Authorization: Bearer $DEVICE_TOKEN" -H "Content-Type: application/json" \
  -d '{"state":{"running":true,"volume":8},"results":[{"id":1,"ok":true}]}'
```

## 🐳 Container

The image runs the app as an unprivileged user. Its entrypoint starts as root only to hand the data volume to that user (volumes written by older, root-run images are root-owned, so existing databases keep working) and then drops root. `docker-compose.yml` adds a read-only root filesystem, `cap_drop: ALL` (keeping only what the entrypoint needs), `no-new-privileges`, `init`, and makes the tunnel wait until the API reports healthy. The tunnel token is passed as `TUNNEL_TOKEN`, not on the command line. Run one worker only: the rate limits are counted in memory.

| Variable (in `.env`) | Default | Meaning |
|---|---|---|
| `GATEWAY_DATA_VOLUME` | `gateway-data` | name of the Docker volume that holds the SQLite database. **Existing installs: set it to the volume you already use** (`docker volume ls`, for example `legacy_gateway-data`), otherwise the next start uses a new empty database. A fixed name means renaming the folder never loses data again |
| `GATEWAY_BIND` | `0.0.0.0` | address the API port 8080 is published on; `127.0.0.1` keeps it off the LAN (the tunnel does not need it) |
| `CLOUDFLARED_IMAGE` | `cloudflare/cloudflared:latest` | pin a version, for example `cloudflare/cloudflared:2025.1.0` |

The CI `docker` job builds this image and runs it the way compose does, on a root-owned database volume, then checks that it is healthy, runs as uid 10001, and logs in again after a restart.

Note: `.env` is loaded into the API container as a whole, so the API process also sees `CLOUDFLARE_TUNNEL_TOKEN`. If you want to avoid that, keep the tunnel token in a separate file for the tunnel only.

`/openapi-3.0.json` (`?scope=v1` for the current API only) is the same API description converted to OpenAPI 3.0.3, for tools that only read 3.0 such as Cloudflare API Shield schema validation. `/openapi.json` stays the native 3.1 document.

The first deploy of this version (data backup, the two `.env` changes, checks, Cloudflare notes, rollback) is in `docs/DEPLOY.md`.

## 🚦 CI and optional auto-deploy

`.github/workflows/ci.yml` runs the tests and a Docker build on every pull request and every push to `master`. No secrets are needed: the tests run offline.

Auto-deploy is **off** until you turn it on. It runs on a self-hosted GitHub runner on your home server (outbound connection only, no open ports), only for pushes to `master` after the tests pass:

1. On the server, add a self-hosted runner with the label `homelab` (repo Settings, Actions, Runners).
2. Keep your real `.env` on the server, for example `/opt/api-gateway/.env`. It is never stored in GitHub and never baked into the image.
3. Repo Settings, Secrets and variables, Actions, **Variables**: `DEPLOY_ENABLED=true`, `DEPLOY_ENV_FILE=/opt/api-gateway/.env`, and `COMPOSE_PROJECT=<name of your running stack>` (find it with `docker compose ls`; a different name fails with a container-name clash instead of starting a second stack). Also put `GATEWAY_DATA_VOLUME` in the server's `.env` (see Container below).
4. Optional: Settings, Environments, `production`, add required reviewers to approve each deploy.
5. Self-hosted runners should not run code from strangers: set Actions to require approval for all outside collaborators.

## ☁️ Cloudflare Tunnel Setup

1. Go to **Cloudflare Zero Trust** → **Networks** → **Tunnels**
2. Create a new tunnel → Select **Docker**
3. Copy the tunnel token to `.env` as `CLOUDFLARE_TUNNEL_TOKEN`
4. Add **Public Hostname**:
   - Subdomain: `api`
   - Domain: `your-domain.com`
   - Service: `http://api-gateway:8080`
5. Save and your gateway is now publicly accessible at `https://api.your-domain.com`

---

## 🏗️ Architecture

```
┌─────────────┐
│   Clients   │ (Python apps, web apps, mobile apps)
└──────┬──────┘
       │ HTTPS + JWT
       ▼
┌─────────────────────────────────────┐
│     Cloudflare Tunnel (Optional)    │
└──────────────┬──────────────────────┘
               │
               ▼
┌──────────────────────────────────────┐
│        FastAPI API Gateway           │
│  ┌────────────────────────────────┐  │
│  │  JWT Auth (4-level RBAC)       │  │
│  │  Rate Limiting (user + API)    │  │
│  │  Input Validation              │  │
│  └────────────────────────────────┘  │
│  ┌────────────────────────────────┐  │
│  │  Proxy Routes                  │  │
│  │  /weather   /nasa              │  │
│  │  /geo       /library           │  │
│  │  /telephone /email             │  │
│  └────────────────────────────────┘  │
│  ┌────────────────────────────────┐  │
│  │  Health Monitoring             │  │
│  │  /software  /hardware          │  │
│  │  (push heartbeats → DB)        │  │
│  └────────────────────────────────┘  │
│  ┌────────────────────────────────┐  │
│  │  Admin: /settings              │  │
│  │  /users /apis /roles           │  │
│  │  /software  /hardware          │  │
│  └────────────────────────────────┘  │
│  ┌────────────────────────────────┐  │
│  │  SQLite: users, api_config,    │  │
│  │  role_limits, software,        │  │
│  │  hardware                      │  │
│  └────────────────────────────────┘  │
└──────────┬───────────────────────────┘
           │ Server-side API keys
           ▼
┌────────────────────────────────────────┐
│     External APIs (Keys Hidden)        │
│  OpenWeather • Geoapify • IPRegistry   │
│  search.ch • NASA • Open Library       │
│             Resend                     │
└────────────────────────────────────────┘
```

---

## 🛡️ Security

Before deploying, follow the **[security hardening and migration checklist](docs/SECURITY_HARDENING.md)**. These changes have not been deployed automatically; this is not a guarantee that the service has no vulnerabilities.

- **API keys** - Stored server-side; restrict log access and redact infrastructure logs.
- **Password hashing** - Argon2id with a random per-password salt and separate HMAC pepper; legacy bcrypt hashes migrate on successful login.
- **JWT tokens** - One-hour maximum lifetime, required claims, and credential/state-bound revocation.
- **4-level RBAC** - Non-Root administrators may manage only strictly lower-ranked accounts.
- **Login throttling** - Persistent budgets of 10/account and 50/socket peer per 15-minute fixed window, before password hashing. Tunnel clients share the source budget.
- **Authenticated API quotas** - Per-user and per-API counters remain in-memory/per-worker.
- **Validation/errors** - Sensitive input and provider details are omitted from handled errors; see the checklist for remaining limitations.
- **Audit/logging** - A central action audit trail is not implemented. Access logs are disabled while legacy Grade credentials remain in URLs.
- **Secrets** - Keep environment values and secret files outside Git; back up the password pepper separately from the database.
- **Release requirements** - Existing JWTs require re-login; image-only rollback cannot verify migrated Argon2id passwords. Review the documented backup/rollback procedure and residual risks.

---

## 📚 Documentation

- **[CLAUDE.md](CLAUDE.md)** - Full developer reference (structure, patterns, env vars)
- **[RATE_LIMITING.md](RATE_LIMITING.md)** - Comprehensive rate limiting guide
- **[SECURITY.md](SECURITY.md)** - Security policy and best practices
- **[CONTRIBUTING.md](CONTRIBUTING.md)** - Contribution guidelines
- **[.env.example](.env.example)** - Environment configuration template
- **[Wiki](../../wiki)** - Detailed guides and tutorials
- **[API Reference](https://api.novaroma-homelab.uk/docs)** - Interactive Swagger UI

---

## 🤝 Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

---

## 📝 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

## 👤 Author

**JestingDart4369**

- GitHub: [@JestingDart4369](https://github.com/JestingDart4369)

---

## 🙏 Acknowledgments

- [FastAPI](https://fastapi.tiangolo.com/) - Modern web framework
- [OpenWeather](https://openweathermap.org/) - Weather data
- [Geoapify](https://www.geoapify.com/) - Geocoding services
- [IPRegistry](https://ipregistry.co/) - IP geolocation
- [search.ch](https://tel.search.ch/) - Swiss telephone directory
- [NASA](https://api.nasa.gov/) - Space and astronomy data
- [Open Library](https://openlibrary.org/) - Book data and covers
- [Resend](https://resend.com/) - Email API
- [Cloudflare](https://www.cloudflare.com/) - Tunnel infrastructure

---

## 📊 Project Status

🟢 **Production Ready** - Live at https://api.novaroma-homelab.uk

**Current state:**
- ⚡ 4-level role-based access control (user / admin / superAdmin / Root)
- ⚡ Per-user and per-API rate limiting with live admin controls
- 💻 Push-based health monitoring for software and hardware (stale detection, free-form config)
- 📞 Swiss telephone directory integration
- 🚀 NASA APOD + EPIC satellite imagery
- 📚 Open Library book search + Internet Archive S3
- 🔒 Input validation, audit logging, self-modification guards
- ⚙️ Live settings panel (/settings) — no restart needed for config changes

Built with love by JestingDart4369
