#!/usr/bin/env bash
# One-time / idempotent host preparation for RaushPBX data directories. Run with sudo.
#   sudo deploy/prepare-host.sh
# The generated Asterisk config directory is written by rpbx_api (uid 2001) and read by
# Asterisk (gid 2000): setgid directory owned by 2001:2000, no access for others.
set -euo pipefail
cd "$(dirname "$0")/.."

DATA_DIR="$(grep -E '^RPBX_DATA_DIR=' .env 2>/dev/null | cut -d= -f2- || true)"
DATA_DIR="${DATA_DIR:-/mnt/ai-data/raush-pbx}"

install -d -m 0750 "$DATA_DIR/asterisk"
install -d -o 2001 -g 2000 -m 2750 "$DATA_DIR/asterisk/generated"
ls -ld "$DATA_DIR/asterisk/generated"
