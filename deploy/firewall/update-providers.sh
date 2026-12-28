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

# The networks, separated by commas. The same limits as in the panel, once more here: whatever
# the container says, it cannot open the server to everybody.
read_networks() {
  local networks
  networks="$(docker exec rpbx_api rpbx-admin list-networks "$@")" || return 1
  { grep -xE '([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}' |
      awk -F'[./]' '$5 >= 8 && $5 <= 32 && $1 > 0 && $1 != 127 && $1 < 224' | head -n 16 | paste -sd, || true; } <<< "$networks"
}
if ! phones="$(read_networks phone)" || ! managers="$(read_networks management --confirmed)" ||
   ! in_force="$(read_networks management)"; then
  echo "could not read the networks from rpbx_api; sets left unchanged" >&2
  exit 1
fi
# Only the rules of install.sh --default-drop have these sets.
tried=""
if nft list set inet rpbx managers >/dev/null 2>&1; then
  [ "$in_force" = "$managers" ] || tried="$in_force"
else
  managers=""
fi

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
if [ -n "$managers" ]; then
  # A list that waits for its confirmation in the panel ends in the kernel, whatever happens to
  # the panel meanwhile. It is not in the file for the next start.
  {
    echo "flush set inet rpbx tried"
    [ -z "$tried" ] || echo "add element inet rpbx tried { ${tried//,/ timeout 70s,} timeout 70s }"
  } | nft -f -
fi
# For the next start, before the panel runs. Not while install.sh still waits for a confirmation.
[ -f /etc/rpbx/rpbx.nft.new ] || mv "$rules" /etc/rpbx/sets.nft
echo "providers: ${elements[*]:-none}"
echo "phone networks: ${phones:-unchanged}"
echo "management networks: ${managers:-not limited here}${tried:+ (tried: $tried)}"
