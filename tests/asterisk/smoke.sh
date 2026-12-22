#!/usr/bin/env bash
# Smoke test for the rpbx/asterisk image: starts it, checks PJSIP, dialplan and ARI, then
# writes generated config files and reloads them through ARI (as rpbx_api will do).
# Usage: tests/asterisk/smoke.sh [image]   (needs docker, sudo, curl; uses host network)
set -euo pipefail

IMAGE="${1:-rpbx/asterisk:ci}"
NAME=rpbx_asterisk_ci
ARI_PW=ci-ari-password
AMI_PW=ci-ami-password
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
  -e RPBX_ARI_PASSWORD="$ARI_PW" \
  -e RPBX_AMI_PASSWORD="$AMI_PW" \
  -v "$GEN:/etc/asterisk/rpbx:ro" \
  "$IMAGE" >/dev/null

step "waiting for Asterisk"
for _ in $(seq 1 60); do
  if ax "core waitfullybooted" >/dev/null 2>&1; then break; fi
  sleep 1
done
ax "core show version" | grep -q "Asterisk 24"

step "base config: no static extensions, echo test, generated context"
if ax "pjsip show endpoints" | grep -q "Endpoint:  1"; then
  echo "unexpected static extension in pjsip.conf"; exit 1
fi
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

<<<<<<< HEAD
code() { curl -s -o /dev/null -w '%{http_code}' -u "rpbx:$ARI_PW" "$ARI$1"; }
test "$(code /asterisk/config/dynamic/res_pjsip/endpoint/1099)" = 200

step "removing an endpoint: sorcery lookup says 404 (the ARI endpoint list may still show it)"
sudo sh -c "printf '; empty\n' > $GEN/pjsip_rpbx.conf"
curl -fsS -X PUT -u "rpbx:$ARI_PW" "$ARI/asterisk/modules/res_pjsip.so"
sleep 2
test "$(code /asterisk/config/dynamic/res_pjsip/endpoint/1099)" = 404
if ax "pjsip show endpoints" | grep -q "1099/1099"; then echo "1099 still configured"; exit 1; fi
=======
step "AMI on loopback: login and PJSIPShowContacts (as rpbx_api uses it)"
ss -tln | grep -q "127.0.0.1:8483"
ami() {
  python3 - "$1" <<'PY'
import socket, sys
s = socket.create_connection(("127.0.0.1", 8483), timeout=5)
f = s.makefile("rb")
f.readline()
def send(**kv):
    s.sendall(("".join(f"{k}: {v}\r\n" for k, v in kv.items()) + "\r\n").encode())
def read():
    lines = []
    while (line := f.readline().decode().strip()):
        lines.append(line)
    return dict(l.split(": ", 1) for l in lines if ": " in l)
send(Action="Login", Username="rpbx", Secret=sys.argv[1], Events="off")
r = read()
if r.get("Response") != "Success":
    sys.exit("login: " + str(r))
send(Action="PJSIPShowContacts", ActionID="t")
r = read()
ok = r.get("Response") == "Success" or "No Contacts" in r.get("Message", "")
print("contacts:", r.get("Response"), r.get("Message"))
sys.exit(0 if ok else "PJSIPShowContacts: " + str(r))
PY
}
ami "$AMI_PW"
if ami wrong-password 2>/dev/null; then echo "AMI accepted a wrong password"; exit 1; fi
>>>>>>> a6310de (Status API: Asterisk info (ARI) and per-extension registration (AMI PJSIPShowContacts), cached 5 s)

echo "OK: Asterisk smoke test passed"
