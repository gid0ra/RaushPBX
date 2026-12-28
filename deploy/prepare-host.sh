#!/usr/bin/env bash
# One-time / idempotent host preparation for RaushPBX data directories. Run with sudo.
#   sudo deploy/prepare-host.sh [--no-firewall]
# On a new installation it also turns on the firewall (deploy/firewall) and asks for a confirmation.
# The generated Asterisk config and the sound library are written by rpbx_api (uid 2001) and read
# by Asterisk (gid 2000): setgid directories owned by 2001:2000, no access for others.
# Phone recordings are written by Asterisk and taken in (then deleted) by rpbx_api: group-writable.
# Voicemail is written by Asterisk (2000:2000) and read by rpbx_api as a member of group 2000.
# Cisco firmware for TFTP is put in tftp/ by the admin and read by rpbx_prov; rpbx_api writes it
# only when a backup is restored.
# backups/ holds the encrypted backups, only for rpbx_api.
# tls/server is read by rpbx_web (member of group 2001); tls/ca stays with rpbx_api.
# hostd/ holds the socket of the optional host service (deploy/hostd).
set -euo pipefail
cd "$(dirname "$0")/.."

DATA_DIR="$(grep -E '^RPBX_DATA_DIR=' .env 2>/dev/null | cut -d= -f2- || true)"
[ -n "$DATA_DIR" ] || { echo "RPBX_DATA_DIR is not set in .env" >&2; exit 1; }

NEW=""
[ -e "$DATA_DIR/asterisk" ] || NEW=1

install -d -m 0750 "$DATA_DIR/asterisk"
install -d -o 2001 -g 2000 -m 2750 "$DATA_DIR/asterisk/generated"
install -d -o 2001 -g 2000 -m 2750 "$DATA_DIR/asterisk/sounds"
install -d -o 2001 -g 2000 -m 2770 "$DATA_DIR/asterisk/recordings"
install -d -o 2000 -g 2000 -m 0775 "$DATA_DIR/asterisk/spool"
install -d -o 2000 -g 2000 -m 0770 "$DATA_DIR/asterisk/spool/voicemail"
install -d -o 2001 -g 2001 -m 0755 "$DATA_DIR/tftp"
install -d -o 2001 -g 2001 -m 0700 "$DATA_DIR/backups"
install -d -o root -g 2001 -m 0750 "$DATA_DIR/hostd"
install -d -o 2001 -g 2001 -m 0750 "$DATA_DIR/tls" "$DATA_DIR/tls/server"
install -d -o 2001 -g 2001 -m 0700 "$DATA_DIR/tls/ca"
ls -ld "$DATA_DIR/asterisk/generated" "$DATA_DIR/asterisk/sounds" "$DATA_DIR/asterisk/recordings" \
  "$DATA_DIR/asterisk/spool/voicemail"

# Never for an installation that is there already: an update must not close anything.
if [ -n "$NEW" ] && [ "${1:-}" != "--no-firewall" ]; then
  if ! command -v nft >/dev/null; then
    echo "The firewall needs nftables (apt install nftables), then: sudo deploy/firewall/install.sh --default-drop" >&2
  elif [ -t 0 ]; then
    deploy/firewall/install.sh --default-drop || true
  else
    echo "The firewall is off. Turn it on with: sudo deploy/firewall/install.sh --default-drop" >&2
  fi
fi
