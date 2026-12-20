#!/usr/bin/env bash
# Install the RaushPBX nftables rules as a systemd unit. Run with sudo on the server.
#   sudo deploy/firewall/install.sh 172.30.20.0/24
set -euo pipefail
LAN_CIDR="${1:?usage: install.sh <LAN_CIDR>}"
here="$(cd "$(dirname "$0")" && pwd)"

install -d -m 0755 /etc/rpbx
sed "s|@LAN_CIDR@|${LAN_CIDR}|g" "$here/rpbx.nft" > /etc/rpbx/rpbx.nft
nft -c -f /etc/rpbx/rpbx.nft           # syntax check before applying
install -m 0644 "$here/rpbx-firewall.service" /etc/systemd/system/rpbx-firewall.service
systemctl daemon-reload
systemctl enable --now rpbx-firewall.service
systemctl restart rpbx-firewall.service
nft list table inet rpbx
