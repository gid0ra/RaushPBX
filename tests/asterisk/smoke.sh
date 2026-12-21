#!/usr/bin/env bash
# Smoke test for the rpbx/asterisk image: starts it, checks PJSIP, dialplan and ARI, then
# writes generated config files and reloads them through ARI (as rpbx_api will do).
# Usage: tests/asterisk/smoke.sh [image]   (needs docker, sudo, curl; uses host network)
set -euo pipefail

IMAGE="${1:-rpbx/asterisk:ci}"
NAME=rpbx_asterisk_ci
ARI_PW=ci-ari-password
ARI=http://127.0.0.1:8482/ari
GEN="$(mktemp -d)"

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then docker logs "$NAME" 2>&1 | tail -80 || true; fi
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  sudo rm -rf "$GEN"
  exit "$status"
}
trap cleanup EXIT

ax() { docker exec "$NAME" asterisk -rx "$1"; }
step() { echo "--- $*"; }

# Same ownership as deploy/prepare-host.sh: written by uid 2001, read by group 2000 (asterisk).
sudo chown 2001:2000 "$GEN"
sudo chmod 2750 "$GEN"

docker run -d --name "$NAME" --network host \
  -e RPBX_LAN_CIDR=127.0.0.0/8 \
  -e RPBX_EXT_1001_PASSWORD=ci1001password1234 \
  -e RPBX_EXT_1002_PASSWORD=ci1002password1234 \
  -e RPBX_ARI_PASSWORD="$ARI_PW" \
  -v "$GEN:/etc/asterisk/rpbx:ro" \
  "$IMAGE" >/dev/null

step "waiting for Asterisk"
for _ in $(seq 1 60); do
  if ax "core waitfullybooted" >/dev/null 2>&1; then break; fi
  sleep 1
done
ax "core show version" | grep -q "Asterisk 24"

step "static endpoints and dialplan"
ax "pjsip show endpoints" | grep -q "1001/1001"
ax "pjsip show endpoints" | grep -q "1002/1002"
ax "dialplan show 600@internal" | grep -q "Echo"
ax "dialplan show rpbx-extensions" | grep -q "Context 'rpbx-extensions'"

step "ARI on loopback with auth"
ss -tln | grep -q "127.0.0.1:8482"
test "$(curl -s -o /dev/null -w '%{http_code}' "$ARI/asterisk/info")" = 401
curl -fsS -u "rpbx:$ARI_PW" "$ARI/asterisk/info" | grep -q '"system"'

step "generated config is loaded after an ARI module reload"
sudo tee "$GEN/pjsip_rpbx.conf" >/dev/null <<'CONF'
[1099](endpoint-internal)
auth = 1099
aors = 1099
callerid = "Generated" <1099>

[1099](auth-userpass)
username = 1099
password = ci1099password1234

[1099](aor-single)
CONF
sudo tee "$GEN/extensions_rpbx.conf" >/dev/null <<'CONF'
[rpbx-extensions](+)
exten => 1099,1,NoOp(rpbx-generated)
CONF
sudo sh -c "chown 2001:2000 $GEN/*.conf && chmod 0640 $GEN/*.conf"

curl -fsS -X PUT -u "rpbx:$ARI_PW" "$ARI/asterisk/modules/res_pjsip.so"
curl -fsS -X PUT -u "rpbx:$ARI_PW" "$ARI/asterisk/modules/pbx_config.so"
sleep 2
ax "pjsip show endpoints" | grep -q "1099/1099"
ax "dialplan show 1099@internal" | grep -q "rpbx-generated"
ax "pjsip show endpoints" | grep -q "1001/1001"

echo "OK: Asterisk smoke test passed"
