#!/usr/bin/env bash
# Smoke test for the rpbx/asterisk image: starts it, checks PJSIP, dialplan and ARI, then
# writes generated config files and reloads them through ARI (as rpbx_api will do).
# Usage: tests/asterisk/smoke.sh [image]   (needs docker, sudo, curl; uses host network)
set -euo pipefail

IMAGE="${1:-rpbx/asterisk:ci}"
NAME=rpbx_asterisk_ci
SIM=rpbx_trunksim_ci
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
ARI_PW=ci-ari-password
AMI_PW=ci-ami-password
ARI=http://127.0.0.1:8482/ari
GEN="$(mktemp -d)"

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    docker logs "$NAME" 2>&1 | tail -80 || true
    echo "--- test provider"; docker logs "$SIM" 2>&1 | tail -30 || true
  fi
  docker rm -f "$NAME" "$SIM" >/dev/null 2>&1 || true
  sudo rm -rf "$GEN"
  exit "$status"
}
trap cleanup EXIT

ax() { docker exec "$NAME" asterisk -rx "$1"; }
step() { echo "--- $*"; }
# Reads all input (grep -q may exit early and break the pipe under pipefail: exit 141).
has() { grep -c -- "$1" >/dev/null; }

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
ax "core show version" | has "Asterisk 24"

step "base config: no static extensions, echo test, generated context"
if ax "pjsip show endpoints" | has "Endpoint:  1"; then
  echo "unexpected static extension in pjsip.conf"; exit 1
fi
ax "dialplan show 600@internal" | has "Echo"
ax "dialplan show rpbx-extensions" | has "Context 'rpbx-extensions'"

step "ARI on loopback with auth"
ss -tln | has "127.0.0.1:8482"
test "$(curl -s -o /dev/null -w '%{http_code}' "$ARI/asterisk/info")" = 401
curl -fsS -u "rpbx:$ARI_PW" "$ARI/asterisk/info" | has '"system"'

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
ax "pjsip show endpoints" | has "1099/1099"
ax "dialplan show 1099@internal" | has "rpbx-generated"

code() { curl -s -o /dev/null -w '%{http_code}' -u "rpbx:$ARI_PW" "$ARI$1"; }
test "$(code /asterisk/config/dynamic/res_pjsip/endpoint/1099)" = 200

step "removing an endpoint: sorcery lookup says 404 (the ARI endpoint list may still show it)"
sudo sh -c "printf '; empty\n' > $GEN/pjsip_rpbx.conf"
curl -fsS -X PUT -u "rpbx:$ARI_PW" "$ARI/asterisk/modules/res_pjsip.so"
sleep 2
test "$(code /asterisk/config/dynamic/res_pjsip/endpoint/1099)" = 404
if ax "pjsip show endpoints" | has "1099/1099"; then echo "1099 still configured"; exit 1; fi

step "AMI on loopback: login and PJSIPShowContacts (as rpbx_api uses it)"
ss -tln | has "127.0.0.1:8483"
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

step "trunk: registration at the test provider (tests/trunksim)"
docker run -d --name "$SIM" --network host \
  -v "$REPO/tests/trunksim:/etc/asterisk:ro" \
  --entrypoint /usr/bin/tini "$IMAGE" -- sh -c \
  'mkdir -p /var/lib/asterisk/db /var/log/asterisk /var/spool/asterisk /var/run/asterisk /var/cache/asterisk &&
   chown -R asterisk:asterisk /var/lib/asterisk/db /var/log/asterisk /var/spool/asterisk /var/run/asterisk /var/cache/asterisk &&
   exec asterisk -f -vvv' >/dev/null
for _ in $(seq 1 60); do
  if docker exec "$SIM" asterisk -rx "core waitfullybooted" >/dev/null 2>&1; then break; fi
  sleep 1
done

# Same shape as backend/src/rpbx/asterisk/templates/pjsip_rpbx.conf.j2 renders a trunk.
trunk_conf() {
  sudo tee "$GEN/pjsip_rpbx.conf" >/dev/null <<CONF
[trunk-sim]
type = endpoint
transport = transport-udp
context = from-trunk
disallow = all
allow = alaw,ulaw
aors = trunk-sim
outbound_auth = trunk-sim-auth-$2
direct_media = no
rtp_symmetric = yes
force_rport = yes
rewrite_contact = yes
dtmf_mode = rfc4733
send_pai = yes

[trunk-sim]
type = aor
contact = sip:127.0.0.1:5090
qualify_frequency = 60

[trunk-sim]
type = identify
endpoint = trunk-sim
match = 127.0.0.1

[trunk-sim-auth-$2]
type = auth
auth_type = userpass
username = 9000
password = $1

[trunk-sim]
type = registration
transport = transport-udp
outbound_auth = trunk-sim-auth-$2
server_uri = sip:127.0.0.1:5090
client_uri = sip:9000@127.0.0.1:5090
contact_user = 9000
endpoint = trunk-sim
line = yes
expiration = 300
retry_interval = 60
forbidden_retry_interval = 300
max_retries = 1000000

[lan-only](+)
permit = 192.0.2.10/32
CONF
  sudo sh -c "chown 2001:2000 $GEN/*.conf && chmod 0640 $GEN/*.conf"
  for m in res_pjsip.so res_pjsip_outbound_registration.so; do
    curl -fsS -X PUT -u "rpbx:$ARI_PW" "$ARI/asterisk/modules/$m"
  done
}
wait_registration() {
  for _ in $(seq 1 20); do
    if ax "pjsip show registrations" | has "$1"; then return 0; fi
    sleep 1
  done
  ax "pjsip show registrations"; return 1
}

trunk_conf SimTrunk-Pass-123 a1
wait_registration "Registered"
test "$(code /asterisk/config/dynamic/res_pjsip/endpoint/trunk-sim)" = 200

step "trunk: registration status through AMI (as rpbx_api reads it)"
python3 - "$AMI_PW" <<'PY'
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
assert read().get("Response") == "Success"
send(Action="PJSIPShowRegistrationsOutbound", ActionID="r")
status = None
while True:
    m = read()
    if m.get("Event") == "OutboundRegistrationDetail" and m.get("ObjectName") == "trunk-sim":
        status = m.get("Status")
    if m.get("EventList") == "Complete" or m.get("Response") == "Error":
        break
print("registration:", status)
sys.exit(0 if status == "Registered" else f"unexpected registration status {status}")
PY

step "trunk: outbound call reaches the provider with the dialed number"
ax "channel originate PJSIP/5551234@trunk-sim application Wait 3" >/dev/null
for _ in $(seq 1 10); do
  if docker logs "$SIM" 2>&1 | has "RPBX-SIM-IN 5551234"; then break; fi
  sleep 1
done
docker logs "$SIM" 2>&1 | has "RPBX-SIM-IN 5551234"

step "outbound route: 9 + number, failover to the second trunk, caller ID per trunk and extension"
# Same shape as backend/src/rpbx/asterisk/templates/*.j2 render (see test_asterisk_unit.py).
# trunk-bad sends caller ID 666, which the test provider refuses with 503.
sudo tee -a "$GEN/pjsip_rpbx.conf" >/dev/null <<'CONF'

[trunk-bad]
type = endpoint
transport = transport-udp
context = from-trunk
disallow = all
allow = alaw,ulaw
aors = trunk-bad
outbound_auth = trunk-sim-auth-a1

[trunk-bad]
type = aor
contact = sip:127.0.0.1:5090
CONF
sudo tee "$GEN/extensions_rpbx.conf" >/dev/null <<'CONF'
[rpbx-extensions](+)

[rpbx-outbound](+)
include => rpbx-out-outside

[rpbx-out-outside]
exten => _9X.,1,Set(RPBX_NUM=${FILTER(0-9*#+,${EXTEN:1})})
 same => n,GotoIf($[${LEN(${RPBX_NUM})} = ${LEN(${EXTEN:1})}]?rpbx-dial-outside,s,1)
 same => n,Goto(rpbx-dial-outside,refused,1)

[rpbx-dial-outside]
exten => s,1,Gosub(rpbx-category,${RPBX_NUM},1)
 same => n,Set(RPBX_CAT=${GOSUB_RETVAL})
 same => n,Set(RPBX_ORIG_CID=${CALLERID(num)})
 same => n,NoOp(RaushPBX outbound outside: ${RPBX_ORIG_CID} -> ${RPBX_NUM} (${RPBX_CAT}))
 same => n,Set(CALLERID(num)=${IF($["${RPBX_OUT_CID}" != ""]?${RPBX_OUT_CID}:666)})
 same => n,Dial(PJSIP/${RPBX_NUM}@trunk-bad,120)
 same => n,GotoIf($["${DIALSTATUS}" != "CHANUNAVAIL" & "${DIALSTATUS}" != "CONGESTION"]?done)
 same => n,Set(CALLERID(num)=${IF($["${RPBX_OUT_CID}" != ""]?${RPBX_OUT_CID}:02155550000)})
 same => n,Dial(PJSIP/${RPBX_NUM}@trunk-sim,120)
 same => n(done),GotoIf($["${DIALSTATUS}" = "BUSY"]?busy)
 same => n,GotoIf($["${DIALSTATUS}" = "CHANUNAVAIL" | "${DIALSTATUS}" = "CONGESTION"]?failed)
 same => n,Hangup()
 same => n(busy),Busy(5)
 same => n,Hangup()
 same => n(failed),Congestion(5)
 same => n,Hangup()

exten => refused,1,NoOp(RaushPBX outbound outside: number refused, invalid characters)
 same => n,Congestion(5)
 same => n,Hangup()

; Test only: a caller whose extension has its own outbound caller ID (set_var in pjsip).
[rpbx-smoke-cid]
exten => _9X.,1,Set(RPBX_OUT_CID=+982155550001)
 same => n,Goto(internal,${EXTEN},1)
CONF
sudo sh -c "chown 2001:2000 $GEN/*.conf && chmod 0640 $GEN/*.conf"
for m in res_pjsip.so pbx_config.so; do curl -fsS -X PUT -u "rpbx:$ARI_PW" "$ARI/asterisk/modules/$m"; done
sleep 2
ax "dialplan show 905551234@internal" | has "rpbx-out-outside"
test "$(ax "dialplan show 09121234567@rpbx-category" | grep -o 'Return(mobile)')" = "Return(mobile)"
test "$(ax "dialplan show 0044123@rpbx-category" | grep -o 'Return(international)')" = "Return(international)"
test "$(ax "dialplan show 02155551234@rpbx-category" | grep -o 'Return(national)')" = "Return(national)"
test "$(ax "dialplan show 115@rpbx-category" | grep -o 'Return(emergency)')" = "Return(emergency)"

sim_log() {
  for _ in $(seq 1 15); do
    if docker logs "$SIM" 2>&1 | has "$1"; then return 0; fi
    sleep 1
  done
  echo "provider did not log: $1"; return 1
}
ax "channel originate Local/905551234@internal application Wait 5" >/dev/null
sim_log "RPBX-SIM-REFUSED 05551234"
sim_log "RPBX-SIM-IN 05551234 FROM 02155550000"
ax "channel originate Local/905557777@rpbx-smoke-cid application Wait 5" >/dev/null
sim_log "RPBX-SIM-IN 05557777 FROM +982155550001"

step "outbound route: a dialed number with other characters never reaches Dial"
refused_count() { docker logs "$NAME" 2>&1 | grep -c "number refused, invalid characters" || true; }
# Through ARI, so the number reaches the dialplan exactly as written (quotes, & and spaces).
for num in '95551&x' '95552"' '95553" = "' '95554)' '95555 x'; do
  before="$(refused_count)"
  python3 - "$num" "$ARI_PW" <<'PY'
import base64, json, sys, urllib.request
body = json.dumps({"endpoint": f"Local/{sys.argv[1]}@internal", "extension": "600",
                   "context": "internal"}).encode()
req = urllib.request.Request("http://127.0.0.1:8482/ari/channels", data=body, method="POST",
                             headers={"Content-Type": "application/json"})
token = base64.b64encode(f"rpbx:{sys.argv[2]}".encode()).decode()
req.add_header("Authorization", "Basic " + token)
urllib.request.urlopen(req, timeout=5).read()
PY
  for _ in $(seq 1 10); do
    if [ "$(refused_count)" -gt "$before" ]; then break; fi
    sleep 1
  done
  if [ "$(refused_count)" -le "$before" ]; then echo "not refused: $num"; exit 1; fi
done
if docker logs "$SIM" 2>&1 | has "RPBX-SIM-IN 555[1-5] FROM"; then
  echo "a filtered number reached the provider"; exit 1
fi

step "trunk: a wrong password is rejected by the provider"
# A new auth id (as rpbx_api renders on a password change) makes Asterisk register again now.
trunk_conf wrong-password-1 b2
wait_registration "Rejected"

echo "OK: Asterisk smoke test passed"
