#!/usr/bin/env bash
# Install the RaushPBX nftables rules as systemd units. Run with sudo on the server.
#   sudo deploy/firewall/install.sh 192.168.1.0/24
#   sudo deploy/firewall/install.sh 192.168.1.0/24,10.20.0.0/16
#   sudo deploy/firewall/install.sh 192.168.1.0/24 --rtp-from-anywhere
# The phone networks given here count until the first update from the panel (seconds later).
# --rtp-from-anywhere: accept voice (RTP) from any address, for providers that send audio
# from other servers than their SIP address. SIP stays limited to the phone networks and the providers.
set -euo pipefail
PHONE_NETWORKS="${1:?usage: install.sh <subnet>[,<subnet>...] [--rtp-from-anywhere]}"
RTP_RULE="# voice (RTP) only from the phone networks and the providers"
if [ "${2:-}" = "--rtp-from-anywhere" ]; then
  RTP_RULE="meta nfproto ipv4 udp dport 10000-10999 accept"
elif [ -n "${2:-}" ]; then
  echo "unknown option: $2" >&2
  exit 2
fi
here="$(cd "$(dirname "$0")" && pwd)"

install -d -m 0755 /etc/rpbx /usr/local/lib/rpbx
sed -e "s|@PHONE_NETWORKS@|${PHONE_NETWORKS}|" -e "s|@RTP_ANY@|${RTP_RULE}|" "$here/rpbx.nft" > /etc/rpbx/rpbx.nft
nft -c -f /etc/rpbx/rpbx.nft           # syntax check before applying
install -m 0755 "$here/update-providers.sh" /usr/local/lib/rpbx/update-providers.sh
for unit in rpbx-firewall.service rpbx-firewall-providers.service rpbx-firewall-providers.timer; do
  install -m 0644 "$here/$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
systemctl enable --now rpbx-firewall.service
systemctl restart rpbx-firewall.service
systemctl enable --now rpbx-firewall-providers.timer
/usr/local/lib/rpbx/update-providers.sh
nft list table inet rpbx
