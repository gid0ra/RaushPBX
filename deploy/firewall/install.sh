#!/usr/bin/env bash
# Install the RaushPBX nftables rules as systemd units. Run with sudo on the server.
#
#   sudo deploy/firewall/install.sh --default-drop
#       For a server that only runs RaushPBX: everything is closed except SIP and voice (phone
#       networks, providers), the panel and SSH (management networks). Goes back by itself after
#       60 seconds unless you confirm.
#   sudo deploy/firewall/install.sh 192.168.1.0/24[,10.20.0.0/16]
#       For a server with other services: only the PBX's own ports are limited.
#
# The networks (default: RPBX_LAN_CIDR) count until the first update from the panel, seconds later.
# --rtp-from-anywhere: accept voice (RTP) from any address, for providers that send audio
#   from other servers than their SIP address. SIP stays limited.
# --yes: do not ask for a confirmation (only at the console, or for a new device).
set -euo pipefail
usage() { sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }

RULES=rpbx.nft NETWORKS="" YES=""
RTP_RULE="# voice (RTP) only from the phone networks and the providers"
for arg in "$@"; do
  case "$arg" in
    --default-drop) RULES=rpbx-default-drop.nft ;;
    --rtp-from-anywhere) RTP_RULE="meta nfproto ipv4 udp dport 10000-10999 accept" ;;
    --yes) YES=1 ;;
    -*) usage ;;
    *) [ -z "$NETWORKS" ] || usage; NETWORKS="$arg" ;;
  esac
done
here="$(cd "$(dirname "$0")" && pwd)"
setting() { grep -E "^$1=" "$here/../../.env" 2>/dev/null | cut -d= -f2- || true; }
NETWORKS="${NETWORKS:-$(setting RPBX_LAN_CIDR)}"
[[ "$NETWORKS" =~ ^[0-9./,]+$ ]] || usage
DATA_DIR="$(setting RPBX_DATA_DIR)"

UNITS=/etc/systemd/system LIB=/usr/local/lib/rpbx FILE=/etc/rpbx/rpbx.nft
install -d -m 0755 /etc/rpbx "$LIB"

# The panel's lists when it runs already, so that nobody is cut off in between.
# Only sensible subnets are taken from the container (as in update-providers.sh).
listed() {
  docker exec rpbx_api rpbx-admin list-networks "$@" 2>/dev/null </dev/null |
    grep -xE '([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}' |
    awk -F'[./]' '$5 >= 8 && $5 <= 32 && $1 > 0 && $1 != 127 && $1 < 224' | head -n 16 | paste -sd, || true
}
PHONES="$(listed phone)" MANAGERS="$(listed management --confirmed)"
SSH_PORTS="$(sshd -T 2>/dev/null | awk '$1 == "port" && $2 ~ /^[0-9]+$/ {print $2}' | paste -sd, || true)"
sed -e "s|@PHONE_NETWORKS@|${PHONES:-$NETWORKS}|" -e "s|@MANAGEMENT_NETWORKS@|${MANAGERS:-$NETWORKS}|" \
  -e "s|@SSH_PORTS@|${SSH_PORTS:-22}|" -e "s|@RTP_ANY@|${RTP_RULE}|" "$here/$RULES" > "$FILE.new"
nft -c -f "$FILE.new"                  # syntax check before applying

if [ "$RULES" = rpbx-default-drop.nft ] && [ -z "$YES" ]; then
  # Until the confirmation the new rules are only in the kernel: the timer brings the old ones
  # back, and so does a restart.
  cat > "$LIB/firewall-revert.sh" <<'REVERT'
#!/bin/sh
nft delete table inet rpbx
[ ! -f /etc/rpbx/rpbx.nft ] || nft -f /etc/rpbx/rpbx.nft
[ ! -f /etc/rpbx/sets.nft ] || nft -f /etc/rpbx/sets.nft
rm -f /etc/rpbx/rpbx.nft.new
REVERT
  chmod 0755 "$LIB/firewall-revert.sh"
  echo "These ports are open on this server now. Afterwards only the PBX's own ports stay open"
  echo "(SSH and the panel for ${MANAGERS:-$NETWORKS}):"
  ss -Hltun | awk '$5 !~ /^(127\.|\[::1\])/ {print "  " $1, $5}' | sort -u
  systemctl stop rpbx-firewall-revert.timer 2>/dev/null || true
  systemd-run --quiet --unit=rpbx-firewall-revert --on-active=60 --timer-property=AccuracySec=1s \
    "$LIB/firewall-revert.sh"
  nft -f "$FILE.new"
  echo
  echo "The firewall is on for 60 seconds. This connection says nothing, because it was open"
  if [ -n "$MANAGERS" ]; then echo "before: open the panel and, if you use it, a NEW SSH connection now."
  else echo "before: if you use SSH, open a NEW connection now."; fi
  answer=""
  read -r -t 55 -p "Does everything work? Type yes to keep it: " answer || true
  if [ "$answer" != yes ] || ! systemctl stop rpbx-firewall-revert.timer 2>/dev/null; then
    echo
    echo "Not confirmed: the rules from before come back at the end of the 60 seconds." >&2
    exit 1
  fi
fi

rm -f /etc/rpbx/sets.nft
mv "$FILE.new" "$FILE"
install -m 0755 "$here/update-providers.sh" "$LIB/update-providers.sh"
for unit in rpbx-firewall.service rpbx-firewall-providers.service rpbx-firewall-providers.timer; do
  install -m 0644 "$here/$unit" "$UNITS/$unit"
done
systemctl daemon-reload
systemctl enable rpbx-firewall.service
systemctl restart rpbx-firewall.service
systemctl enable --now rpbx-firewall-providers.timer
if [ -n "$DATA_DIR" ]; then            # a change in the panel counts within seconds
  sed "s|@DIR@|$DATA_DIR/hostd|" "$here/rpbx-firewall-providers.path" > "$UNITS/rpbx-firewall-providers.path"
  systemctl daemon-reload
  systemctl enable rpbx-firewall-providers.path
  systemctl restart rpbx-firewall-providers.path
fi
"$LIB/update-providers.sh" || echo "the panel does not run yet: its networks and providers follow within 5 minutes" >&2
nft list table inet rpbx
