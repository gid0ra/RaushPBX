#!/usr/bin/env bash
# Install rpbx-hostd, the host service behind some panel functions. Run with sudo on the server.
#   sudo deploy/hostd/install.sh            install or update
#   sudo deploy/hostd/install.sh --remove
# Without it the panel works as before and shows that these functions are not available.
set -euo pipefail
cd "$(dirname "$0")/../.."
UNIT=/etc/systemd/system/rpbx-hostd.service
PROGRAM=/usr/local/lib/rpbx/rpbx_hostd.py

if [ "${1:-}" = "--remove" ]; then
  systemctl disable --now rpbx-hostd.service 2>/dev/null || true
  rm -f "$UNIT" "$PROGRAM"
  systemctl daemon-reload
  echo "rpbx-hostd removed"
  exit 0
elif [ -n "${1:-}" ]; then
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
systemctl --no-pager --lines=0 status rpbx-hostd.service
