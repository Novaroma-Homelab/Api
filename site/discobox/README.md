# Discobox website control page

`control.html` is a drop-in page for the Discobox website (the GitHub Pages site in the Discobox repo). It replaces the old
`Control` page, which only linked to the board's own login screen on the home WiFi.

## Install it

1. In the Discobox repo, replace `website/src/pages/control.html` with this file. Nothing else changes: the build finds the
   page and its menu entry by itself (`<!-- menu: top -->`, `<!-- order: 20 -->` at the top of the file).
2. Preview: `python3 scripts/serve_website.py` in the Discobox repo, then open `/control.html`.
3. Commit and push; the Pages workflow publishes it.

## What it does

Log in with an account of the Novaroma API (`POST /v1/auth/tokens`). The page then polls `GET /v1/devices/discobox/state`
every 3 seconds (paused while the tab is hidden) and shows online or offline, the title, artist, track, volume, signal and
uptime. The buttons (start, stop, previous, next, quieter, louder) send commands with
`POST /v1/devices/discobox/commands` and follow each one until it is done, failed, expired or unconfirmed. Root also gets a
console box; admins see the recent commands. It makes no other calls.

## What the API side needs

- The device `discobox` exists and the board has its token (`POST /v1/devices` and `POST /v1/devices/discobox/tokens`).
- Each person who may use the page has an account and a grant on the device: `read` to watch, `control` to press buttons
  (`PUT /v1/devices/discobox/grants/{user_id}`; admins always have both).
- `CORS_ALLOWED_ORIGINS` on the server contains `https://discobox.novaroma-homelab.uk` (it is in the default and in `.env.example`).

## Safety

- The API address is fixed in the page (`data-api`). On `localhost` only, `?api=http://127.0.0.1:8094` points the page at a
  test server; on the real site the parameter is ignored, so a crafted link cannot send a password anywhere else.
- The password goes only to the API and is never stored. The login token lives in `sessionStorage` (this tab only), lasts an
  hour and is dropped on logout or when the API rejects it.
- Everything shown from the device is added as text, never as markup. The page has no dependencies.

## Develop without the board

`scripts/fake_discobox.py` in this repo is a simulated Discobox that speaks the real sync protocol:

    DISCOBOX_TOKEN=dvc_... python scripts/fake_discobox.py --api http://127.0.0.1:8080

Start the API, create the device with `expected_interval_s` of 5 so that "offline" shows after 15 seconds, give the fake
the token, and the page behaves as it will with the real board.

## Tests

`tests/js/control.test.js` (Node and jsdom, against a fake of the API) and `tests/test_control_page.py` (the calls the page
makes exist in the API, the website origin passes CORS, no unsafe DOM calls). Run `make js-deps` once, then `make test`.
