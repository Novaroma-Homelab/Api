# Deploy checklist

For the first deploy of the `/v1` API, devices, health, the container hardening and the endpoint tree. Run the commands on the
server in the folder that holds `docker-compose.yml` and `.env`. Never paste a password into a command line: the examples read it
without echo.

## Before you start
- [ ] CI is green on the pull request (both `test` and `docker`).
- [ ] The pull request is merged into `master` (or you deploy the branch on purpose).

## 1. Protect the data
- [ ] Find the database volume: `docker volume ls` (it ends in `_gateway-data`, for example `legacy_gateway-data`) and the stack name: `docker compose ls`.
- [ ] Back it up (the file is a copy of `gateway.db`):
  `docker run --rm -v VOLUME:/data:ro -v "$PWD":/backup python:3.12-slim tar czf /backup/gateway-data-$(date +%F).tgz -C /data .`
- [ ] Check the archive is not empty: `tar tzf gateway-data-*.tgz`.

## 2. Edit the server `.env` (never commit it)
- [ ] `GATEWAY_DATA_VOLUME=VOLUME` (the name from step 1). **Without it the next start uses a new, empty database.**
- [ ] `CORS_ALLOWED_ORIGINS=https://novaroma-homelab.uk,https://svenja.novaroma-homelab.uk,https://discobox.novaroma-homelab.uk`
      (a copied `.env.example` overrides the new default, so the website page is blocked until this is set).
- [ ] Leave `BOOTSTRAP_ADMIN_USERNAME` and `BOOTSTRAP_ADMIN_PASSWORD` unset: the admin already exists.
- [ ] Optional: `GATEWAY_BIND=127.0.0.1` if nothing on your LAN calls port 8080 directly (the tunnel does not need it);
      `CLOUDFLARED_IMAGE=cloudflare/cloudflared:<version>` to pin the tunnel; `HEALTH_CRITICAL`, `HEALTH_EXIT_AFTER_FAILURES` (see README, Health).

## 3. Deploy
- [ ] `git pull` (on `master`), then `docker compose up -d --build`.
- [ ] `docker compose ps`: `api-gateway` turns **healthy**, then `cloudflared` starts (it waits for it).
- [ ] `docker compose logs api-gateway`: once, `[BOOTSTRAP] Moved N software/hardware entries into devices`, and no traceback.
- [ ] Optional automatic deploys instead: README, "CI and optional auto-deploy" (`DEPLOY_ENABLED`, `DEPLOY_ENV_FILE`, `COMPOSE_PROJECT`).

## 4. Check it (from your own computer)
- [ ] `curl https://api.novaroma-homelab.uk/health` gives `{"ok":true}` and `/v1/health` gives `{"status":"ok"}`.
- [ ] Log in (201 and an `access_token`):
  `read -rsp 'Password: ' PW; echo; jq -n --arg u YOUR_USER --arg p "$PW" '{username:$u,password:$p}' | curl -sS -X POST https://api.novaroma-homelab.uk/v1/auth/tokens -H 'Content-Type: application/json' -d @-`
- [ ] An old client still works: an unversioned call such as `/weather?city=Zurich` answers with a `Deprecation` header.
- [ ] `https://api.novaroma-homelab.uk/endpoints` and `/docs` open.
- [ ] As admin, `GET /v1/health/components`: `database` is `up`, the outside APIs are `unknown` until they are used.
- [ ] `GET /v1/devices?type=hardware` lists the entries that were moved from `/hardware`; your old SDK clients keep pushing heartbeats to `/hardware/{name}/heartbeat`.

## 5. Discobox
- [ ] `POST /v1/devices` with `{"slug":"discobox","name":"Discobox","type":"discobox","expected_interval_s":30}`.
- [ ] `POST /v1/devices/discobox/tokens`: the token is shown once. Put it in the firmware's `secrets.h`, not in git.
- [ ] Give each person access: `PUT /v1/devices/discobox/grants/{user_id}` with `{"level":"read"}` or `{"level":"control"}`.
- [ ] Before the board is ready, try it with the simulator: `DISCOBOX_TOKEN=... python scripts/fake_discobox.py --api https://api.novaroma-homelab.uk --once`, then `GET /v1/devices/discobox/state` shows it online.
- [ ] Copy `site/discobox/control.html` to `website/src/pages/control.html` in the Discobox repo, push, open `https://discobox.novaroma-homelab.uk/control.html` and log in.

## 6. Cloudflare
- [ ] Tunnel public hostname `api.novaroma-homelab.uk` points to `http://api-gateway:8080`. Nothing new is needed for `/v1`, `/endpoints` or the device calls.
- [ ] If **Cloudflare Access** protects the API hostname, the website page and the board cannot get through a login page. Add a Bypass policy
      (or give the board a service token) for the paths they use: `/v1/auth/tokens`, `/v1/devices/*`.
- [ ] If calls fail with a challenge page or 403, look at Security, Events: Bot Fight Mode or a WAF rule may be challenging the board (it is not a browser).
- [ ] **Cloudflare does not list endpoints by itself.** Endpoint lists in API Shield come from
      [API Discovery](https://developers.cloudflare.com/api-shield/security/api-discovery/), which needs the paid API Shield add-on on Enterprise,
      proxied traffic and at least 500 requests per endpoint in 10 days, or from an OpenAPI file you upload under
      [Schema validation](https://developers.cloudflare.com/api-shield/security/schema-validation/). That importer is built for OpenAPI 3.0;
      this API produces 3.1 (`/openapi.json`), which it only partly accepts, and it does not support `anyOf` in parameter schemas.
- [ ] For that upload use the 3.0 version: `https://api.novaroma-homelab.uk/openapi-3.0.json?scope=v1` (only the current `/v1` API, 72 operations)
      or without `?scope=v1` (everything, including the deprecated paths). Download it first
      (`curl -o openapi-3.0.json URL`), then upload the file in the dashboard under Security, API Shield, Schema validation.

## Rolling back
- [ ] `docker compose down`, `git checkout` the previous commit, `docker compose up -d --build`.
- [ ] The new columns and tables are harmless to the old code, and the old software and hardware tables were never changed. Entries
      you changed after the move exist only in `devices`; if you need the old state exactly, stop the stack and restore the backup from step 1
      (`tar xzf` into the volume).
