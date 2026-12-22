#!/usr/bin/env bash
# Fill the "providers" set of the RaushPBX firewall with the trunk providers' addresses.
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

{
  echo "flush set inet rpbx providers"
  if [ "${#elements[@]}" -gt 0 ]; then
    (IFS=,; echo "add element inet rpbx providers { ${elements[*]} }")
  fi
} | nft -f -
echo "providers: ${elements[*]:-none}"
