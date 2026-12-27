#!/usr/bin/env bash
# Fill the sets of the RaushPBX firewall: "providers" with the trunk providers' addresses,
# "phones" with the phone networks saved in the panel.
# Run by rpbx-firewall-providers.timer every 5 minutes and by install.sh; safe to run by hand.
# Does nothing when the firewall (table inet rpbx) is not installed.
set -euo pipefail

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

if ! networks="$(docker exec rpbx_api rpbx-admin list-networks phone)"; then
  echo "could not read the phone networks from rpbx_api; sets left unchanged" >&2
  exit 1
fi
phones=()
while IFS= read -r net; do
  [ -z "$net" ] && continue
  if [[ ! "$net" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]]; then
    echo "ignoring unexpected line: $net" >&2
    continue
  fi
  phones+=("$net")
done <<< "$networks"

{
  echo "flush set inet rpbx providers"
  if [ "${#elements[@]}" -gt 0 ]; then
    (IFS=,; echo "add element inet rpbx providers { ${elements[*]} }")
  fi
  # Never empty the phone networks: without an answer the current ones stay.
  if [ "${#phones[@]}" -gt 0 ]; then
    echo "flush set inet rpbx phones"
    (IFS=,; echo "add element inet rpbx phones { ${phones[*]} }")
  fi
} | nft -f -
echo "providers: ${elements[*]:-none}"
echo "phone networks: ${phones[*]:-unchanged}"
