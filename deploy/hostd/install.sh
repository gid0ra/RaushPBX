#!/usr/bin/env bash
# Install rpbx-hostd, the host service behind some panel functions. Run with sudo on the server.
#   sudo deploy/hostd/install.sh            install or update
#   sudo deploy/hostd/install.sh --remove
# It also installs the updater (deploy/update) when Docker and minisign are there.
# Without it the panel works as before and shows that these functions are not available.
set -euo pipefail
cd "$(dirname "$0")/../.."
UNIT=/etc/systemd/system/rpbx-hostd.service
PROGRAM=/usr/local/lib/rpbx/rpbx_hostd.py
UNITS=/etc/systemd/system
LIB=/usr/local/lib/rpbx

if [ "${1:-}" = "--remove" ]; then
  systemctl disable --now rpbx-hostd.service 2>/dev/null || true
  systemctl disable --now rpbx-update.path rpbx-update-check.timer 2>/dev/null || true
  systemctl disable rpbx-update.service 2>/dev/null || true
  rm -f "$UNIT" "$PROGRAM" "$UNITS"/rpbx-update.{path,service} "$UNITS"/rpbx-update-check.{timer,service} "$LIB"/{rpbx_update,trust}.py
  rm -f /etc/rpbx/update.json
  systemctl daemon-reload
  echo "rpbx-hostd removed"
  exit 0
elif [ -n "${1:-}" ] && [ "$1" != "--updated" ]; then  # --updated: called by the updater
  echo "unknown option: $1" >&2
  exit 2
fi

DATA_DIR="$(grep -E '^RPBX_DATA_DIR=' .env 2>/dev/null | cut -d= -f2- || true)"
# The path goes into a systemd unit: only characters that mean nothing special there.
[[ "$DATA_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]] || { echo "RPBX_DATA_DIR in .env is missing or not usable" >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 is needed" >&2; exit 1; }

# rpbx_api (gid 2001) may enter the directory and use the socket, but change nothing in it.
install -d -o root -g 2001 -m 0750 "$DATA_DIR/hostd"
install -d -m 0755 /usr/local/lib/rpbx
install -m 0644 deploy/hostd/rpbx_hostd.py "$PROGRAM"
sed "s|@DIR@|$DATA_DIR/hostd|" deploy/hostd/rpbx-hostd.service > "$UNIT"
chmod 0644 "$UNIT"
systemctl daemon-reload
systemctl enable rpbx-hostd.service
systemctl restart rpbx-hostd.service

# The updater. Its key list is taken once; later lists must be signed (deploy/release/trust.py).
if command -v docker >/dev/null && command -v minisign >/dev/null; then
  install -d -m 0755 /etc/rpbx
  install -d -m 0700 /var/lib/rpbx-update
  if [ ! -f /etc/rpbx/update.json ]; then
    HOME_DIR="$(pwd -P)" DATA_DIR="$DATA_DIR" python3 -I -c \
      'import json, os; print(json.dumps({"home": os.environ["HOME_DIR"], "data": os.environ["DATA_DIR"]}))' \
      > /etc/rpbx/update.json
  fi
  install -m 0644 deploy/update/rpbx_update.py deploy/release/trust.py "$LIB/"
  install -m 0644 deploy/update/rpbx-update.service deploy/update/rpbx-update-check.{service,timer} "$UNITS/"
  sed "s|@DIR@|$DATA_DIR/hostd|" deploy/update/rpbx-update.path > "$UNITS/rpbx-update.path"
  if [ ! -f /var/lib/rpbx-update/trusted-keys.json ]; then
    python3 -I "$LIB/trust.py" init --state /var/lib/rpbx-update/trusted-keys.json \
      --keys deploy/release/keys || echo "no updates from the panel: no release keys" >&2
  fi
  systemctl daemon-reload
  systemctl enable rpbx-update.service rpbx-update.path rpbx-update-check.timer
  systemctl restart rpbx-update.path rpbx-update-check.timer
else
  echo "no updates from the panel: docker and minisign are needed (apt install minisign)" >&2
fi
systemctl --no-pager --lines=0 status rpbx-hostd.service
