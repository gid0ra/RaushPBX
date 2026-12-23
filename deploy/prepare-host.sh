#!/usr/bin/env bash
# One-time / idempotent host preparation for RaushPBX data directories. Run with sudo.
#   sudo deploy/prepare-host.sh
# The generated Asterisk config and the sound library are written by rpbx_api (uid 2001) and read
# by Asterisk (gid 2000): setgid directories owned by 2001:2000, no access for others.
# Phone recordings are written by Asterisk and taken in (then deleted) by rpbx_api: group-writable.
set -euo pipefail
cd "$(dirname "$0")/.."

DATA_DIR="$(grep -E '^RPBX_DATA_DIR=' .env 2>/dev/null | cut -d= -f2- || true)"
DATA_DIR="${DATA_DIR:-/mnt/ai-data/raush-pbx}"

install -d -m 0750 "$DATA_DIR/asterisk"
install -d -o 2001 -g 2000 -m 2750 "$DATA_DIR/asterisk/generated"
install -d -o 2001 -g 2000 -m 2750 "$DATA_DIR/asterisk/sounds"
install -d -o 2001 -g 2000 -m 2770 "$DATA_DIR/asterisk/recordings"
ls -ld "$DATA_DIR/asterisk/generated" "$DATA_DIR/asterisk/sounds" "$DATA_DIR/asterisk/recordings"
