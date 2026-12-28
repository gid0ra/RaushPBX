#!/usr/bin/env bash
# Fill the sets of the RaushPBX firewall: "providers" with the trunk providers' addresses,
# "phones" and "managers" with the networks saved in the panel.
# Run by rpbx-firewall-providers.timer every 5 minutes, by .path after a change in the panel, and by
# install.sh; safe to run by hand.
# Does nothing when the firewall (table inet rpbx) is not installed.
set -euo pipefail

# Taken first: a change that comes while this runs starts it again.
DATA_DIR="$(sed -n 's|^PathExists=\(.*\)/firewall-request$|\1|p' /etc/systemd/system/rpbx-firewall-providers.path 2>/dev/null || true)"
[ -z "$DATA_DIR" ] || rm -f "$DATA_DIR/firewall-request"

if ! nft list table inet rpbx >/dev/null 2>&1; then
  echo "RaushPBX firewall is not installed; nothing to do"
  exit 0
fi

# Keep the current set if the API cannot be asked (container down): never empty it by mistake.
if ! sources="$(docker exec rpbx_api rpbx-admin firewall-sources)"; then
  echo "could not read the provider addresses from rpbx_api; set left unchanged" >&2
  exit 1
fi

elements=()
while IFS= read -r ip; do
  [ -z "$ip" ] && continue
  if [[ ! "$ip" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
    echo "ignoring unexpected line: $ip" >&2
    continue
  fi
  elements+=("$ip")
done <<< "$sources"

read_networks() {  # phone|management: the networks, separated by commas
  local networks net out=()
  networks="$(docker exec rpbx_api rpbx-admin list-networks "$1")" || return 1
  while IFS= read -r net; do
    [ -z "$net" ] && continue
    if [[ ! "$net" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]]; then
      echo "ignoring unexpected line: $net" >&2
      continue
    fi
    out+=("$net")
  done <<< "$networks"
  (IFS=,; echo "${out[*]}")
}
if ! phones="$(read_networks phone)" || ! managers="$(read_networks management)"; then
  echo "could not read the networks from rpbx_api; sets left unchanged" >&2
  exit 1
fi
# Only the rules of install.sh --default-drop have this set.
nft list set inet rpbx managers >/dev/null 2>&1 || managers=""

rules="$(mktemp /etc/rpbx/.sets.XXXXXX)"
trap 'rm -f "$rules"' EXIT

{
  echo "flush set inet rpbx providers"
  if [ "${#elements[@]}" -gt 0 ]; then
    (IFS=,; echo "add element inet rpbx providers { ${elements[*]} }")
  fi
  # Never empty these: without an answer the current ones stay.
  if [ -n "$phones" ]; then
    echo "flush set inet rpbx phones"
    echo "add element inet rpbx phones { $phones }"
  fi
  if [ -n "$managers" ]; then
    echo "flush set inet rpbx managers"
    echo "add element inet rpbx managers { $managers }"
  fi
} > "$rules"
nft -f "$rules"
# For the next start, before the panel runs. Not while install.sh still waits for a confirmation.
[ -f /etc/rpbx/rpbx.nft.new ] || mv "$rules" /etc/rpbx/sets.nft
echo "providers: ${elements[*]:-none}"
echo "phone networks: ${phones:-unchanged}"
echo "management networks: ${managers:-not limited here}"
