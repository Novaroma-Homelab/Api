#!/bin/sh
# Container entrypoint. Started as root, it fixes the ownership of the data volume (volumes written by older
# images are root-owned) and then drops to an unprivileged user before running the command. Started as an
# unprivileged user (docker run --user ...), it just runs the command.
set -eu

APP_USER="${APP_USER:-app}"
DATA_DIR="${DATA_DIR:-/app/data}"

if [ "$(id -u)" = "0" ]; then
  uid="$(id -u "$APP_USER")"
  gid="$(id -g "$APP_USER")"
  chown -R "$uid:$gid" "$DATA_DIR" || echo "warning: could not change the owner of $DATA_DIR" >&2
  exec setpriv --reuid="$uid" --regid="$gid" --clear-groups --no-new-privs "$@"
fi

exec "$@"
