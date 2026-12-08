#!/usr/bin/env python3
"""A simulated Discobox for developing the website control page and the firmware without the board.

It speaks the real device protocol: every few seconds it calls POST /v1/devices/{slug}/sync with its state, receives
the queued commands, applies them to a little player and reports the results on the next call. The wait between calls
is the one the API asks for (2 s while someone is watching, otherwise the device's own interval).

    python scripts/fake_discobox.py --api http://127.0.0.1:8080 --token dvc_...        (or DISCOBOX_TOKEN=dvc_...)

Get a token with POST /v1/devices/discobox/tokens (admin). The token is never printed.
"""
import argparse
import os
import sys
import time

import httpx


class FakeDiscobox:
    PLAYLIST = [("Dive Back In Time", "JAWS"), ("Neon Nights", "The Turntables"), ("Mirror Ball", "Studio 85"),
                ("Laser Love", "Disco Dust"), ("Last Dance", "Funky Friday")]

    def __init__(self, token, slug="discobox", max_volume=30):
        self.token, self.slug, self.max_volume = token, slug, max_volume
        self.running, self.track, self.volume = False, 1, 8
        self.health = "ok"
        self.pending = []                 # results of commands, kept until a sync went through
        self.started = time.monotonic()

    def state(self):
        title, artist = self.PLAYLIST[self.track - 1]
        return {"running": self.running, "audio": True, "track": self.track, "title": title, "artist": artist,
                "volume": self.volume, "max": self.max_volume, "rssi": -52,
                "uptime_s": int(time.monotonic() - self.started), "fw": "Fake Discobox 0.1"}

    def apply(self, action, params):
        """Do what the real box would do. Returns (ok, message), the message is at most 96 characters."""
        if action == "start":
            self.running = True
        elif action == "stop":
            self.running = False
        elif action in ("next", "prev"):
            if self.running:
                step = 1 if action == "next" else -1
                self.track = (self.track - 1 + step) % len(self.PLAYLIST) + 1
        elif action in ("louder", "quieter"):
            self.volume = max(0, min(self.max_volume, self.volume + (2 if action == "louder" else -2)))
        elif action == "console":
            line = str((params or {}).get("line", ""))
            return True, ("ok: " + line)[:96]
        else:
            return False, f"unknown action {action}"[:96]
        return True, ""

    def sync_once(self, client):
        """One call to the API. Raises httpx.HTTPStatusError when it fails; the results stay queued for the next try."""
        body = {"state": self.state(), "health": self.health}
        if self.pending:
            body["results"] = [{"id": r["id"], "ok": r["ok"], **({"message": r["message"]} if r["message"] else {})}
                               for r in self.pending]
        sent = len(self.pending)
        response = client.post(f"/v1/devices/{self.slug}/sync", json=body,
                               headers={"Authorization": f"Bearer {self.token}"})
        response.raise_for_status()
        reply = response.json()
        del self.pending[:sent]
        if reply.get("active") is False:                       # the stop signal: stop and say so
            self.running = False
            self.health = "killed"
        elif self.health == "killed":
            self.health = "ok"
        for command in reply.get("commands", []):
            ok, message = self.apply(command["action"], command.get("params"))
            self.pending.append({"id": command["id"], "ok": ok, "message": message})
        return reply


def main(argv=None):
    parser = argparse.ArgumentParser(description="Simulated Discobox that syncs with the API.")
    parser.add_argument("--api", default="http://127.0.0.1:8080", help="API base URL")
    parser.add_argument("--slug", default="discobox")
    parser.add_argument("--token", default=os.environ.get("DISCOBOX_TOKEN"), help="device token (or set DISCOBOX_TOKEN)")
    parser.add_argument("--once", action="store_true", help="sync one time and exit")
    args = parser.parse_args(argv)
    if not args.token:
        parser.error("a device token is needed: --token or DISCOBOX_TOKEN")
    device = FakeDiscobox(args.token, args.slug)
    with httpx.Client(base_url=args.api, timeout=10) as client:
        while True:
            wait = 5
            try:
                reply = device.sync_once(client)
                wait = reply.get("next_sync_s", 30)
                print(f"synced: {len(reply.get('commands', []))} command(s), next in {wait} s, "
                      f"party {'on' if device.running else 'off'}, track {device.track}, volume {device.volume}", flush=True)
            except httpx.HTTPStatusError as error:
                print(f"sync refused: HTTP {error.response.status_code}", file=sys.stderr, flush=True)
            except httpx.HTTPError as error:
                print(f"sync failed: {type(error).__name__}", file=sys.stderr, flush=True)
            if args.once:
                return 0
            time.sleep(wait)


if __name__ == "__main__":
    sys.exit(main())
