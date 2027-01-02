#!/usr/bin/env bash
# Smoke test for the rpbx/asterisk image: starts it, checks PJSIP, dialplan and ARI, then
# writes generated config files and reloads them through ARI (as rpbx_api will do).
# Usage: tests/asterisk/smoke.sh [image]   (needs docker, sudo, curl; uses host network)
# Call records go to a throwaway PostgreSQL; the schema comes from the backend (pip install ./backend).
set -euo pipefail

IMAGE="${1:-rpbx/asterisk:ci}"
NAME=rpbx_asterisk_ci
SIM=rpbx_trunksim_ci
PG=rpbx_pg_ci
DB_URL=postgresql+asyncpg://rpbx:ci-db-password@127.0.0.1:5482/rpbx
CDR_PW=ciCdrPassword12345
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
ARI_PW=ci-ari-password
AMI_PW=ci-ami-password
ARI=http://127.0.0.1:8482/ari
GEN="$(mktemp -d)"
REC="$(mktemp -d)"

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    docker logs "$NAME" 2>&1 | tail -80 || true
    echo "--- test provider"; docker logs "$SIM" 2>&1 | tail -30 || true
    echo "--- call records"; cdr "select * from cdr order by id" 2>&1 | tail -40 || true
  fi
  docker rm -f "$NAME" "$SIM" "$PG" >/dev/null 2>&1 || true
  sudo rm -rf "${GEN:?}" "${REC:?}"
  exit "$status"
}
trap cleanup EXIT

ax() { docker exec "$NAME" asterisk -rx "$1"; }
cdr() {
  docker exec -e PGPASSWORD=ci-db-password "$PG" \
    psql -h 127.0.0.1 -p 5482 -U rpbx -d rpbx -At -F '|' -c "$1"
}
step() { echo "--- $*"; }
# Reads all input (grep -q may exit early and break the pipe under pipefail: exit 141).
has() { grep -c -- "$1" >/dev/null; }

# Same ownership as deploy/prepare-host.sh: written by uid 2001, read by group 2000 (asterisk).
sudo chown 2001:2000 "$GEN"
sudo chmod 2750 "$GEN"
sudo install -d -o 2001 -g 2000 -m 2770 "$REC" "$REC/calls" "$REC/calls/live" "$REC/calls/done"

step "database for call records (schema and the rpbx_cdr role from the backend)"
# Same authentication as rpbx_db (deploy/postgres/pg_hba.conf): a password also on loopback.
docker run -d --name "$PG" --network host \
  -e POSTGRES_USER=rpbx -e POSTGRES_DB=rpbx -e POSTGRES_PASSWORD=ci-db-password \
  -v "$REPO/deploy/postgres/pg_hba.conf:/etc/rpbx/pg_hba.conf:ro" \
  postgres:17-alpine postgres -c listen_addresses=127.0.0.1 -c port=5482 \
  -c hba_file=/etc/rpbx/pg_hba.conf >/dev/null
for _ in $(seq 1 60); do
  if docker exec "$PG" pg_isready -h 127.0.0.1 -p 5482 -q; then break; fi
  sleep 1
done
if docker exec "$PG" psql -h 127.0.0.1 -p 5482 -U rpbx -d rpbx -w -c "select 1" >/dev/null 2>&1; then
  echo "PostgreSQL accepts loopback connections without a password"; exit 1
fi
RPBX_DATABASE_URL="$DB_URL" python3 -m rpbx.db.migrate upgrade
python3 -c 'import sys; from rpbx.cdr import ensure_writer; ensure_writer(sys.argv[1], sys.argv[2])' \
  "$DB_URL" "$CDR_PW"

docker run -d --name "$NAME" --network host \
  -e RPBX_ARI_PASSWORD="$ARI_PW" \
  -e RPBX_AMI_PASSWORD="$AMI_PW" \
  -e RPBX_CDR_DB_PASSWORD="$CDR_PW" \
  -v "$GEN:/etc/asterisk/rpbx:ro" \
  -v "$REC:/var/lib/rpbx/recordings" \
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

step "a phone can be told to fetch its settings (needs pjsip_notify.conf)"
ax "module show like res_pjsip_notify" | has "Running"

step "sample of the English voice for the panel"
test "$(docker exec "$NAME" stat -c '%s %U' /var/lib/rpbx/recordings/samples/en.ulaw)" = "57279 asterisk"
# Written without root's rights: a link planted by the API cannot reach a file of root.
docker exec "$NAME" sh -ec 'cd /var/lib/rpbx/recordings/samples; rm en.ulaw; echo safe > /root/x
  ln -s /root/x en.ulaw'
docker restart "$NAME" >/dev/null
for _ in $(seq 1 60); do ax "core waitfullybooted" 2>/dev/null | has "fully booted" && break; sleep 1; done
ax "core waitfullybooted" | has "fully booted"
test "$(docker exec "$NAME" cat /root/x)" = safe
docker exec "$NAME" rm /root/x /var/lib/rpbx/recordings/samples/en.ulaw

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
# Phones transfer into [rpbx-transfer], which has internal numbers only.
ax "pjsip show endpoint 1099" | has "TRANSFER_CONTEXT  *: rpbx-transfer"
ax "dialplan show 1099@rpbx-transfer" | has "rpbx-generated"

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

# Config from the real generator (backend installed in CI), plus test-only contexts.
RENDER="$(mktemp -d)"
apply_conf() {  # apply_conf <scenario> [trunk password]
  rm -f "$RENDER"/*.conf
  python3 "$REPO/tests/asterisk/render_config.py" "$RENDER" "$@"
  cat >> "$RENDER/extensions_rpbx.conf" <<'CONF'

; Test only: callers as phones would be, with the channel variables pjsip sets (set_var).
[rpbx-smoke-national]
exten => _X.,1,Set(RPBX_PERM=national)
 same => n,Goto(internal,${EXTEN},1)
[rpbx-smoke-intl]
exten => _X.,1,Set(RPBX_PERM=international)
 same => n,Goto(internal,${EXTEN},1)
[rpbx-smoke-cid]
exten => _X.,1,Set(RPBX_PERM=national)
 same => n,Set(RPBX_OUT_CID=+982155550001)
 same => n,Goto(internal,${EXTEN},1)
[rpbx-smoke-record]
exten => _X!,1,Set(RPBX_REC_TOKEN=424242424)
 same => n,Goto(rpbx-record-sound,${EXTEN},1)
; The "phone": talks after the beep, # ends the recording, 1 keeps it after listening.
[rpbx-smoke-talker]
exten => s,1,Wait(2)
 same => n,Playback(vm-intro)
 same => n,SendDTMF(#)
 same => n,SendDTMF(WWWWWWWW1)
 same => n,Wait(10)
; A caller pressing keys (the extension) two seconds after the menu answered.
[rpbx-smoke-keys]
exten => _X!,1,Wait(2)
 same => n,SendDTMF(${EXTEN})
 same => n,Wait(8)
; Leaves a voicemail: waits for the greeting and the beep, talks, # ends the message.
[rpbx-smoke-vm]
exten => s,1,Wait(14)
 same => n,Playback(vm-intro)
 same => n,SendDTMF(#)
 same => n,Wait(5)
; The same, but hangs up after speaking, as most callers do.
[rpbx-smoke-vm-hangup]
exten => s,1,Wait(14)
 same => n,Playback(vm-intro)
 same => n,Hangup()
; Hangs up during the greeting.
[rpbx-smoke-vm-short]
exten => s,1,Wait(3)
 same => n,Hangup()
; A number in one voice, music, then a number in the voice set meanwhile.
[rpbx-smoke-voice]
exten => s,1,Answer()
 same => n,Set(CHANNEL(language)=rpbx/voices/xx_test_first)
 same => n,SayNumber(3)
 same => n,StartMusicOnHold()
 same => n,Wait(3)
 same => n,StopMusicOnHold()
 same => n,SayNumber(2)
; The dialplan of the queue with a voice; the hangup handler sees the language it leaves behind.
[rpbx-smoke-voice-queue]
exten => s,1,Set(CHANNEL(language)=rpbx/voices/xx_test)
 same => n,Set(CHANNEL(hangup_handler_push)=rpbx-smoke-voice-queue,end,1)
 same => n,Goto(internal,2201,1)
exten => end,1,NoOp(voice after the queue: ${CHANNEL(language)}, the end)
 same => n,Return()
[rpbx-smoke-play]
exten => _X!,1,Answer()
 same => n,Playback(rpbx/sound-${EXTEN})
 same => n,Hangup()
CONF
  sudo cp "$RENDER"/*.conf "$GEN/"
  sudo sh -c "chown 2001:2000 $GEN/*.conf && chmod 0640 $GEN/*.conf"
  for m in app_playback.so app_voicemail.so res_musiconhold.so res_pjsip.so res_pjsip_outbound_registration.so app_queue.so \
    pbx_config.so; do
    curl -fsS -X PUT -u "rpbx:$ARI_PW" "$ARI/asterisk/modules/$m"
  done
  sleep 2
}
wait_registration() {
  for _ in $(seq 1 20); do
    if ax "pjsip show registrations" | has "$1"; then return 0; fi
    sleep 1
  done
  ax "pjsip show registrations"; return 1
}
sim_log() {
  for _ in $(seq 1 15); do
    if docker logs "$SIM" 2>&1 | has "$1"; then return 0; fi
    sleep 1
  done
  echo "provider did not log: $1"; return 1
}
ast_log() {
  for _ in $(seq 1 15); do
    if docker logs "$NAME" 2>&1 | has "$1"; then return 0; fi
    sleep 1
  done
  echo "asterisk did not log: $1"; return 1
}
# Counts the provider's own log lines (not the "Executing ... Verbose(...)" trace lines).
sim_count() { docker logs "$SIM" 2>&1 | grep -v "Executing" | grep -c -- "$1" || true; }
call() { ax "channel originate Local/$1 application Wait ${2:-3}" >/dev/null; }

apply_conf trunk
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
sim_log "RPBX-SIM-IN 5551234"

step "outbound route: 9 + number, failover to the second trunk, caller ID per trunk and extension"
apply_conf routes
ax "dialplan show 905551234@internal" | has "rpbx-out-outside"
test "$(ax "dialplan show 09121234567@rpbx-category" | grep -o 'Return(mobile)')" = "Return(mobile)"
test "$(ax "dialplan show 0044123@rpbx-category" | grep -o 'Return(international)')" = "Return(international)"
test "$(ax "dialplan show 02155551234@rpbx-category" | grep -o 'Return(national)')" = "Return(national)"
test "$(ax "dialplan show 115@rpbx-category" | grep -o 'Return(emergency)')" = "Return(emergency)"
call 905551234@rpbx-smoke-national
sim_log "RPBX-SIM-REFUSED 05551234"
sim_log "RPBX-SIM-IN 05551234 FROM 02155550000"
call 905557777@rpbx-smoke-cid
sim_log "RPBX-SIM-IN 05557777 FROM +982155550001"

if ax "dialplan show 905551234@rpbx-transfer" | has "rpbx-out-outside"; then
  echo "transfers can reach outside numbers"; exit 1
fi

step "permissions: international needs the permission; no permission = internal only"
call 90044123456@rpbx-smoke-national
ast_log "call denied: .* -> 0044123456 is international, extension allowed up to national"
call 90044123456@rpbx-smoke-intl
sim_log "RPBX-SIM-IN 0044123456 FROM"
call 905556666@internal
ast_log "call denied: .* -> 05556666 is national, extension allowed up to internal"
test "$(sim_count "RPBX-SIM-IN 05556666")" = 0
test "$(sim_count "RPBX-SIM-IN 0044123456")" = 1
call 9115@internal  # emergency numbers need no permission
sim_log "RPBX-SIM-IN 115 FROM"

step "outbound route: a dialed number with other characters never reaches Dial"
refused_count() { docker logs "$NAME" 2>&1 | grep -c "number refused, invalid characters" || true; }
# Through ARI, so the number reaches the dialplan exactly as written (quotes, & and spaces).
for num in '95551&x' '95552"' '95553" = "' '95554)' '95555 x'; do
  before="$(refused_count)"
  python3 - "$num" "$ARI_PW" <<'PY'
import base64, json, sys, urllib.request
body = json.dumps({"endpoint": f"Local/{sys.argv[1]}@rpbx-smoke-intl", "extension": "600",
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

step "limits: one call on trunk sim, one outside call in total"
apply_conf limits
sleep 3  # earlier test calls are over
call 905590001@rpbx-smoke-national 20  # the provider holds 0559... calls for 15 s
sim_log "RPBX-SIM-IN 05590001"
# The limits count the trunk channel (set by the pre-dial handler), not the caller.
test "$(ax "group show channels" | grep -c "trunk-sim.*rpbx-trunk")" = 1
call 905551999@rpbx-smoke-national
ast_log "call refused: .* -> 05551999, all 1 outside lines in use"
call 9115@rpbx-smoke-national  # emergency calls ignore the total limit
for _ in $(seq 1 15); do
  if [ "$(sim_count "RPBX-SIM-IN 115 FROM")" -ge 2 ]; then break; fi
  sleep 1
done
test "$(sim_count "RPBX-SIM-IN 115 FROM")" -ge 2
test "$(sim_count "RPBX-SIM-IN 05551999")" = 0

step "inbound: a call from the provider goes to the destination of its number, others the default"
apply_conf inbound
wait_registration "Registered"
sim_call() { docker exec "$SIM" asterisk -rx "channel originate Local/$1@sim-out application Wait 3" >/dev/null; }
sim_call 02155550000
ast_log "RaushPBX inbound 09123334444 -> 02155550000"
ast_log "RaushPBX call 09123334444 -> 1099"
sim_call 02155550001  # a voice menu; no key, so after its one try the fallback (1098)
ast_log "RaushPBX menu 2000 for 09123334444"
ast_log "Executing \[retry@rpbx-ivr-2000:3\]"  # the fallback; its call record is checked below
sim_call 02155550003  # office hours: open
sim_call 02155550004  # office hours: today is a holiday
sim_call 02155550005  # office hours: open on the other weekdays only
ast_log "RaushPBX office hours 2: closed"
ast_log "RaushPBX office hours 3: closed"
sim_call 02199999999
ast_log "RaushPBX inbound 09123334444 -> 02199999999: no route"
ast_log "RaushPBX call 09123334444 -> 1098"
# Some providers put our account name in the request URI and the number called only in To.
python3 "$REPO/tests/asterisk/sip_phone.py" provider 9000 02155550000
test "$(docker logs "$NAME" 2>&1 | grep -c "RaushPBX inbound 09123334444 -> 02155550000")" -ge 2
if docker logs "$NAME" 2>&1 | has "within a Gosub routine"; then echo "LOCAL() outside a Gosub"; exit 1; fi
apply_conf inbound-refuse
sim_call 02188888888
ast_log "inbound call refused: no route for 02188888888"

call 1098@internal  # an internal call (the extension has no phone: not answered)

step "call records: written by Asterisk for internal, outbound and inbound calls and refusals"
ax "module show like cdr_pgsql" | has "cdr_pgsql.so"
count() { cdr "select count(*) from cdr where $1"; }
expect() {  # expect <min count> <where>
  for _ in $(seq 1 15); do
    if [ "$(count "$2")" -ge "$1" ]; then return 0; fi
    sleep 1
  done
  echo "expected at least $1 call records where $2, found $(count "$2")"; exit 1
}
expect 1 "rpbx_direction='outbound' and rpbx_to='05551234' and rpbx_trunk='trunk-sim' and disposition='ANSWERED' and billsec >= 1"
expect 1 "rpbx_direction='outbound' and rpbx_to='05551234' and rpbx_trunk='trunk-bad' and disposition<>'ANSWERED'"
expect 1 "rpbx_to='0044123456' and rpbx_result='denied'"
expect 1 "rpbx_to='05551999' and rpbx_result='limit'"
expect 5 "rpbx_direction='outbound' and rpbx_result='invalid'"
expect 1 "rpbx_direction='inbound' and rpbx_trunk='trunk-sim' and rpbx_from='09123334444' and rpbx_to='02155550000' and rpbx_extension='1099'"
expect 1 "rpbx_direction='inbound' and rpbx_to='02199999999' and rpbx_extension='1098'"
expect 1 "rpbx_direction='inbound' and rpbx_to='02155550001' and rpbx_extension='1098' and rpbx_ivr='2000:-'"
expect 1 "rpbx_direction='inbound' and rpbx_to='02155550003' and rpbx_hours='open' and rpbx_extension='1099'"
expect 1 "rpbx_direction='inbound' and rpbx_to='02155550004' and rpbx_hours='closed' and rpbx_extension='1098'"
expect 1 "rpbx_direction='inbound' and rpbx_to='02155550005' and rpbx_extension='1098'"
expect 1 "rpbx_direction='inbound' and rpbx_to='02188888888' and rpbx_result='no-route'"
expect 1 "rpbx_direction='internal' and rpbx_to='1098' and disposition<>'ANSWERED'"
# Times are UTC: every record started in the last 15 minutes.
test "$(count "start > now() - interval '15 minutes'")" = "$(count "true")"
# The role Asterisk uses can add records but not read them.
if docker exec -e PGPASSWORD="$CDR_PW" "$PG" psql -h 127.0.0.1 -p 5482 -U rpbx_cdr -d rpbx \
    -At -c "select count(*) from cdr" >/dev/null 2>&1; then
  echo "rpbx_cdr can read call records"; exit 1
fi

step "NAT: the public address is applied by a reload; the provider on loopback is local"
ax "pjsip show transport transport-udp" | has "local_net  *: 127.0.0.0/255.0.0.0"
apply_conf nat
ax "pjsip show transport transport-udp" | has "external_media_address  *: 203.0.113.7"
wait_registration "Registered"
ax "channel originate PJSIP/5551299@trunk-sim application Wait 3" >/dev/null
sim_log "RPBX-SIM-IN 5551299"
apply_conf trunk
if ax "pjsip show transport transport-udp" | grep -c "external_media_address  *: 203" >/dev/null; then
  echo "public address still set after removing it"; exit 1
fi
wait_registration "Registered"

step "record a sound by phone: *77 only for the armed extension; a kept recording is renamed"
apply_conf record
ax "dialplan show *77@internal" | has "rpbx-record-sound"
# Any other caller (here a Local channel, no endpoint) is refused.
call "*77@internal"
ast_log "77 refused for"
# The recording itself (the extension check is in *77).
ax "channel originate Local/7@rpbx-smoke-record extension s@rpbx-smoke-talker" >/dev/null
for _ in $(seq 1 30); do
  if docker exec "$NAME" ls /var/lib/rpbx/recordings | has '^7-424242424-[0-9]*\.ok\.wav$'; then break; fi
  sleep 1
done
docker exec "$NAME" ls /var/lib/rpbx/recordings | has '^7-424242424-[0-9]*\.ok\.wav$'
# It has audio (more than the header and a second of 8 kHz 16-bit).
test "$(docker exec "$NAME" sh -c 'stat -c %s /var/lib/rpbx/recordings/7-*.ok.wav')" -gt 16000
# What the API makes of it is played as rpbx/sound-7 (from /var/lib/asterisk/sounds/rpbx).
# -p: Asterisk writes with umask 007, so a copy owned by root would not be readable by it.
docker exec "$NAME" sh -c 'mkdir -p /var/lib/asterisk/sounds/rpbx &&
  cp -p /var/lib/rpbx/recordings/7-*.ok.wav /var/lib/asterisk/sounds/rpbx/sound-7.wav'
call "7@rpbx-smoke-play"
# (the log names the codec: a .wav file is slin)
ast_log "Playing 'rpbx/sound-7.slin'"
sleep 1
if docker logs "$NAME" 2>&1 | has "Playback failed on Local/7@rpbx-smoke-play"; then
  echo "rpbx/sound-7 could not be played"; exit 1
fi
expect 1 "rpbx_to='*77' and rpbx_result='denied'"
expect 1 "rpbx_to='*77' and rpbx_result is null"

step "voices: number rules from the generated folder without a restart, and the one-time sentence"
ax "say load" | has "\[old\]"  # nothing generated: the built-in English rules
VOICE=rpbx/voices/xx_test
docker exec "$NAME" sh -ec 'cd /var/lib/asterisk/sounds/rpbx
  mkdir -p voices/xx_test/digits voices/xx_test_first/digits
  for d in xx_test/digits/2-nd xx_test_first/digits/3; do cp -p sound-7.wav "voices/$d.wav"; done'
sudo tee "$GEN/say_rpbx.conf" >/dev/null <<CONF
[general]
mode = new
[$VOICE]
_[n]um:2 => digits/2-nd
_[n]um:X => digits/\${SAY}
[${VOICE}_first]
_[n]um:X => digits/\${SAY}
CONF
sudo chown 2001:2000 "$GEN/say_rpbx.conf" && sudo chmod 0640 "$GEN/say_rpbx.conf"
ax "module reload app_playback.so" >/dev/null
ax "say load" | has "\[new\]"
(sleep 2; ax "channel originate Local/s@rpbx-smoke-voice application Wait 9" >/dev/null) &
python3 - "$AMI_PW" "$VOICE" <<'PY'
# As the API will do it: when music on hold starts, the language code of that call is changed.
import socket, sys
s = socket.create_connection(("127.0.0.1", 8483), timeout=20)
f = s.makefile("rb")
f.readline()
def send(**kv):
    s.sendall(("".join(f"{k}: {v}\r\n" for k, v in kv.items()) + "\r\n").encode())
def wait(**want):
    while True:
        lines = []
        while (line := f.readline().decode().strip()):
            lines.append(line)
        msg = dict(l.split(": ", 1) for l in lines if ": " in l)
        if all(msg.get(k) == v for k, v in want.items()):
            return msg
send(Action="Login", Username="rpbx", Secret=sys.argv[1], Events="call", ActionID="1")
assert wait(ActionID="1")["Response"] == "Success"
channel = wait(Event="MusicOnHoldStart")["Channel"]
send(Action="Setvar", Channel=channel, Variable="CHANNEL(language)", Value=sys.argv[2],
     ActionID="2")
assert wait(ActionID="2")["Response"] == "Success"
PY
ast_log "digits/3.slin' (language '${VOICE}_first')"
ast_log "digits/2-nd.slin' (language '$VOICE')"
wait
# The message for a wrong number is in the voice of the phone (checked below with a real call).
docker exec "$NAME" sh -ec 'cd /var/lib/asterisk/sounds/rpbx
  rm -r voices; mkdir -p voices/xx_test; cp -p sound-7.wav voices/xx_test/pbx-invalid.wav'
# As the panel writes it: phones and trunks have the voice, a queue its own rules for the position.
apply_conf voice
ax "say load" | has "\[old\]"
ax "pjsip show endpoint 1098" | has "language *: $VOICE"
ax "channel originate Local/s@rpbx-smoke-voice-queue application Wait 6" >/dev/null
ast_log "CHANNEL(language)=${VOICE}_queue"
ast_log "voice after the queue: $VOICE, the end"
phone() { python3 "$REPO/tests/asterisk/sip_phone.py" "$@"; }
phone call 1098 Smoke1098Password-123 1999 | has "^early=183 .* final=404$"
ast_log "Playing 'pbx-invalid\..*' (language '$VOICE')"
docker exec "$NAME" rm -r /var/lib/asterisk/sounds/rpbx/voices

step "call waiting off: one call at a time, also after a transfer"
apply_conf waiting
ax "pjsip show endpoint 1099" | has "GROUP(rpbx-ext) *: 1099"
result="$(phone waiting 1098 Smoke1098Password-123 1099 Smoke1099Password-123 1097 Smoke1097Password-123)"
echo "$result"
echo "$result" | has "^second=486 audio=[2-9]\.[0-9] own=200 caller=connected after=200$"
ast_log "Playing 'vm-isonphone\."
expect 1 "rpbx_from='1097' and rpbx_to='1099' and rpbx_result='busy'"
# A transfer to a wrong number still leaves the other party with, or brings it back to, that phone.
PAIR=(1098 Smoke1098Password-123 1099 Smoke1099Password-123)
test "$(phone transfer "${PAIR[@]}" 1999)" = "transfer=404 caller=connected"
out="$(phone attended "${PAIR[@]}" 1999)"
echo "$out"
echo "$out" | has "rang=yes caller=connected$"
sleep 1
if ax "group show channels" | has "rpbx-ext"; then echo "a mark of an ended call is left"; exit 1; fi

step "messages: phone off, busy, no answer and a full trunk; not answered, each with its cause"
apply_conf messages
wait_registration "Registered"
MSG='^early=183 audio=[1-9]\.[0-9] final='
ONE=(1098 Smoke1098Password-123)
TWO=(1099 Smoke1099Password-123)
said() {  # said <final response> <result in the call record> <number> <sip_phone.py arguments>
  out="$(phone "${@:4}")"
  echo "$out"
  echo "$out" | has "$MSG$1$"
  expect 1 "rpbx_from='1098' and rpbx_to='$3' and rpbx_result='$2' and disposition<>'ANSWERED'"
}
said 480 failed 1097 call "${ONE[@]}" 1097
said 486 busy 1099 refuse "${ONE[@]}" "${TWO[@]}" 1099 busy
said 480 no-answer 1099 refuse "${ONE[@]}" "${TWO[@]}" 1099 ring
# With voicemail: the mailbox. Through a ring group: as before, no message.
phone call "${ONE[@]}" 1096 | has "final=200$"
phone call "${ONE[@]}" 2100 | has "^early=none audio=0.0 final="
# Through the group too, but handed over by a colleague: the caller is told.
out="$(phone handed "${ONE[@]}" "${TWO[@]}" 2100 1097)"
echo "$out"
echo "$out" | has "^message=[1-9]\.[0-9] caller=ended$"
call 905590002@rpbx-smoke-national 20  # the provider holds 0559... calls for 15 s
sim_log "RPBX-SIM-IN 05590002"
said 503 limit 05551998 call "${ONE[@]}" 905551998

step "a change saved in the panel leaves calls in progress and a new registration alone"
# Asterisk reads a file again only when it changed.
LOAD="echo '; changed' | sudo tee -a $GEN/pjsip_rpbx.conf >/dev/null
  curl -fsS -X PUT -u rpbx:$ARI_PW $ARI/asterisk/modules/res_pjsip.so"
phone reload "${ONE[@]}" "${TWO[@]}" "$LOAD" | tee /dev/stderr | has "^answered=200 told=yes busy=486$"

step "voice menus: a key, direct dial, and no key (tries, then the fallback menu)"
apply_conf menu
ax "dialplan show 2000@internal" | has "rpbx-ivr-2000"
ax "dialplan show 2000@rpbx-transfer" | has "rpbx-ivr-2000"
ax "channel originate Local/2000@internal extension 1@rpbx-smoke-keys" >/dev/null
ast_log "Executing \[1@rpbx-ivr-2000:1\]"
ax "channel originate Local/2000@internal extension 1098@rpbx-smoke-keys" >/dev/null
ast_log "Executing \[1098@rpbx-ivr-2000:1\]"
call "2000@internal" 8
ast_log "Goto (rpbx-ivr-2001,s,1)"
ast_log "Executing \[retry@rpbx-ivr-2001:3\]"
expect 1 "rpbx_direction='internal' and rpbx_to='2000'"
expect 1 "rpbx_direction='internal' and rpbx_to='1099'"
# The menu path: the key pressed, direct dial (no key), no key in both menus.
expect 1 "rpbx_to='1099' and rpbx_ivr='2000:1'"
expect 1 "rpbx_to='1098' and rpbx_ivr='2000'"
expect 1 "rpbx_to='2000' and rpbx_ivr like '2000:-/2001%'"

step "ring groups: members ring together or one after another, then the fallback"
ax "dialplan show 2100@internal" | has "rpbx-group-2100"
ax "dialplan show 2101@rpbx-transfer" | has "rpbx-group-2101"
# The smoke extensions have no phone: every Dial ends at once, so the fallback follows.
call "2100@internal"
ast_log "RaushPBX ring group 2100 for"
ast_log "Executing \[s@rpbx-group-2100:7\]"  # the fallback (hang up) after the Dial
call "2101@internal" 6
ast_log "Executing \[s@rpbx-group-2101:7\]"  # the second member
ast_log "Executing \[s@rpbx-group-2101:9\]"  # then the fallback: menu 2001
expect 1 "rpbx_direction='internal' and rpbx_to='2100' and rpbx_ivr='2100'"
expect 1 "rpbx_to='2101' and rpbx_ivr like '2101/2001%'"

step "queues: generated queue loaded; no member can take calls -> the fallback"
ax "queue show rpbx-2200" | has "PJSIP/1098"
ax "queue show rpbx-2200" | has "PJSIP/1099"
ax "moh show classes" | has "Class: default"
# Music of the panel: known without a restart, and suggested when a phone presses hold.
ax "moh show classes" | has "Class: rpbx-music-5"
ax "pjsip show endpoint 1098" | has "moh_suggest *: rpbx-music-5"
ax "dialplan show 2200@rpbx-transfer" | has "rpbx-queue-2200"
call "2200@internal" 6
ast_log "RaushPBX queue 2200: JOINEMPTY"
test "$(cdr "select count(*) from queue_log where event = 'QUEUESTART'")" -ge 1  # queue events reach the database
ast_log "Executing \[s@rpbx-queue-2200:11\]"  # the fallback: menu 2001
expect 1 "rpbx_to='2200' and rpbx_ivr like '2200/2001%'"
test "$(cdr "select count(*) from queue_log where event = 'RPBXREFUSED' and queuename = 'rpbx-2200' and coalesce(nullif(data1, ''), data) = 'JOINEMPTY'")" = 1

step "voicemail: mailbox, MWI, unanswered call leaves a message, PIN change hand-off"
apply_conf voicemail
ax "voicemail show users for rpbx" | has "1098"
if ax "voicemail show users for rpbx" | has "1099"; then
  echo "1099 has no voicemail but got a mailbox"; exit 1
fi
ax "voicemail show zones" | has "Asia/Tehran"  # the time of a message, not the container's UTC
ax "pjsip show endpoint 1098" | has "1098@rpbx"
ax "dialplan show 02155550009@rpbx-inbound" | has "Goto(rpbx-voicemail,1098,1)"
ax "dialplan show *97@internal" | has "VoiceMailMain"
if ax "dialplan show *98@internal" | has "VoiceMailMain"; then
  echo "*98 (any mailbox) must not exist"; exit 1
fi
# Without a mailbox of its own (here a Local channel, no endpoint) *97 refuses.
call "*97@internal"
ast_log "Goto (internal,\*97,9)"  # nobox: refused
# 1098 has no phone: the Dial ends at once and the caller is sent to the mailbox.
ax "channel originate Local/1098@internal extension s@rpbx-smoke-vm" >/dev/null
for _ in $(seq 1 40); do
  if docker exec "$NAME" ls /var/spool/asterisk/voicemail/rpbx/1098/INBOX 2>/dev/null \
    | has '^msg0000\.txt$'; then break; fi
  sleep 1
done
docker exec "$NAME" ls /var/spool/asterisk/voicemail/rpbx/1098/INBOX | has '^msg0000\.wav$'
docker exec "$NAME" cat /var/spool/asterisk/voicemail/rpbx/1098/INBOX/msg0000.txt | has "duration="
ax "voicemail show users for rpbx" | grep 1098 | has " 1$"
expect 1 "rpbx_to='1098' and rpbx_result='voicemail'"
# Whether a message was really stored is in the queue log, also when the caller just hangs up.
vm_events() { cdr "select count(*) from queue_log where event = 'RPBXVOICEMAIL' and agent = '1098' and coalesce(nullif(data1, ''), split_part(data, '|', 1)) = '$1'"; }
test "$(vm_events yes)" = 1
test "$(vm_events no)" = 0
test "$(cdr "select count(*) from queue_log q join cdr c on c.uniqueid = q.callid where q.event = 'RPBXVOICEMAIL' and q.agent = '1098' and c.rpbx_result = 'voicemail'")" = 1
ax "channel originate Local/1098@internal extension s@rpbx-smoke-vm-short" >/dev/null
for _ in $(seq 1 20); do [ "$(vm_events no)" = 1 ] && break; sleep 1; done
test "$(vm_events no)" = 1  # hung up during the greeting
ax "channel originate Local/1098@internal extension s@rpbx-smoke-vm-hangup" >/dev/null
for _ in $(seq 1 40); do [ "$(vm_events yes)" = 2 ] && break; sleep 1; done
test "$(vm_events yes)" = 2  # hung up after speaking
# The PIN check and hand-off (Asterisk runs them as the asterisk user).
test "$(docker exec -u asterisk "$NAME" rpbx-vm-pin check 1098 rpbx 1234 5718)" = VALID
for pin in 1098 5555 2345 98765 12 123456789 12a4; do
  test "$(docker exec -u asterisk "$NAME" rpbx-vm-pin check 1098 rpbx 1234 "$pin")" = INVALID
done
test "$(docker exec -u asterisk "$NAME" rpbx-vm-pin check 1098 rpbx 1234 12)" = INVALID
test "$(docker exec -u asterisk "$NAME" rpbx-vm-pin check 1098 rpbx 1234 1234)" = INVALID
docker exec -u asterisk "$NAME" rpbx-vm-pin set rpbx 1098 5718
test "$(docker exec "$NAME" cat /var/lib/rpbx/recordings/vmpin-1098.txt)" = 5718
if docker exec -u asterisk "$NAME" rpbx-vm-pin set rpbx '1098;x' 5718; then
  echo "rpbx-vm-pin accepted a broken mailbox"; exit 1
fi

step "wrong number: a real INVITE hears the message unanswered, then 404; a transfer loses nobody"
apply_conf cisco  # 1096 and 1097; before the next step, which leaves both registered
# The numbers of others are not touched: the echo test answers, 1096 has no phone now.
test "$(phone call 1097 Smoke1097Password 600 | sed 's/audio=[0-9.]* //')" = "early=none final=200"
test "$(phone call 1097 Smoke1097Password 1096)" = "early=none audio=0.0 final=404"
for num in 1999 "*98" 02155551234; do
  out="$(phone call 1097 Smoke1097Password "$num")"
  echo "$num: $out"
  echo "$out" | has "^early=183 audio=[2-9]\.[0-9] final=404$"
  expect 1 "rpbx_direction='internal' and rpbx_from='1097' and rpbx_extension='1097' and rpbx_to='$num' and rpbx_result='invalid' and disposition<>'ANSWERED'"
done
test "$(count "rpbx_to in ('600', '1096') and rpbx_result='invalid'")" = 0
PAIR=(1097 Smoke1097Password 1096 Smoke1096Password)
test "$(phone transfer "${PAIR[@]}" 1999)" = "transfer=404 caller=connected"
out="$(phone attended "${PAIR[@]}" 1999)"
echo "$out"
echo "$out" | has "rang=yes caller=connected$"

step "Cisco 79xx: answers go to the port in Via/Contact, not the port the phone sent from"
apply_conf cisco
ax "pjsip show endpoint 1096" | has "force_rport  *: false"
ax "pjsip show endpoint 1096" | has "rewrite_contact  *: false"
ax "pjsip show endpoint 1097" | has "force_rport  *: true"
# A phone at 127.0.0.2 sends REGISTER from a random port; Via and Contact name its SIP port,
# without rport. (Asterisk itself holds 5060 on this host, so the phone's port here is 5070:
# the rule is the same, the answer must reach the named port.)
sip_register() {  # sip_register <extension> <password> [contact host] [phone address]
  # prints "named" or "source" (where the answers went), or "refused ..."
  python3 - "$1" "$2" "${3:-${4:-127.0.0.2}}" "${4:-127.0.0.2}" <<'PY'
import hashlib, random, re, socket, sys
user, pw, contact_host = sys.argv[1], sys.argv[2], sys.argv[3]
phone, sip_port, server = sys.argv[4], 5070, ("127.0.0.1", 5060)
named = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
named.bind((phone, sip_port))
named.settimeout(0.3)
sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sender.bind((phone, 0))  # random source port
sender.settimeout(0.3)
call_id, tag = f"{random.getrandbits(48):x}@smoke", f"{random.getrandbits(32):x}"

def register(cseq, auth=""):
    sender.sendto((
        f"REGISTER sip:127.0.0.1 SIP/2.0\r\n"
        f"Via: SIP/2.0/UDP {phone}:{sip_port};branch=z9hG4bK{random.getrandbits(40):x}\r\n"
        f"Max-Forwards: 70\r\nFrom: <sip:{user}@127.0.0.1>;tag={tag}\r\n"
        f"To: <sip:{user}@127.0.0.1>\r\nCall-ID: {call_id}\r\nCSeq: {cseq} REGISTER\r\n"
        f"Contact: <sip:{user}@{contact_host}:{sip_port}>\r\nExpires: 60\r\n"
        f"User-Agent: Cisco-CP7962G/9.4.2\r\n{auth}Content-Length: 0\r\n\r\n"
    ).encode(), server)
    for _ in range(20):  # 6 s
        for where, sock in (("named", named), ("source", sender)):
            try:
                answer = sock.recv(65535).decode(errors="replace")
            except TimeoutError:
                continue
            # Only answers to this REGISTER: Asterisk also sends requests to a registered
            # phone (qualify OPTIONS), and a provisional 100 Trying is not the answer.
            if answer.startswith("SIP/2.0 ") and not answer.startswith("SIP/2.0 100") \
                    and re.search(rf"^CSeq: *{cseq} REGISTER", answer, re.M | re.I):
                return where, answer
    sys.exit("no answer")

where, answer = register(1)
if not answer.startswith("SIP/2.0 401"):
    print("refused " + answer.split("\r\n", 1)[0]); sys.exit(0)
challenge = dict(re.findall(r'(\w+)="?([^",\r\n]+)"?', answer.split("WWW-Authenticate: Digest", 1)[1].split("\r\n", 1)[0]))
uri = "sip:127.0.0.1"
ha1 = hashlib.md5(f"{user}:{challenge['realm']}:{pw}".encode()).hexdigest()
ha2 = hashlib.md5(f"REGISTER:{uri}".encode()).hexdigest()
cnonce = f"{random.getrandbits(32):x}"
response = hashlib.md5(f"{ha1}:{challenge['nonce']}:00000001:{cnonce}:auth:{ha2}".encode()).hexdigest()
auth = (f'Authorization: Digest username="{user}", realm="{challenge["realm"]}", '
        f'nonce="{challenge["nonce"]}", uri="{uri}", response="{response}", algorithm=MD5, '
        f'qop=auth, nc=00000001, cnonce="{cnonce}"\r\n')
where2, answer = register(2, auth)
if not answer.startswith("SIP/2.0 200"):
    print("refused " + answer.split("\r\n", 1)[0]); sys.exit(0)
if where != where2:
    sys.exit(f"challenge went to {where}, 200 OK to {where2}")
print(where)
PY
}
test "$(sip_register 1096 Smoke1096Password)" = named
ax "pjsip show contacts" | has "1096/sip:1096@127.0.0.2:5070"
# These phones' Contact is used as is, so it must be on the LAN (127.0.0.0/8 in this test).
sip_register 1096 Smoke1096Password 192.0.2.10 | has "^refused SIP/2.0 4"
if ax "pjsip show contacts" | has "192.0.2.10"; then echo "contact outside the LAN"; exit 1; fi
# Any other extension keeps force_rport: the answer goes back to the port it came from.
test "$(sip_register 1097 Smoke1097Password)" = source

step "recording of calls: who, when, and through every kind of transfer"
sudo touch "$REC/calls/on"
apply_conf recording
ax "features show" | has "rpbx-rec-key"
sudo python3 "$REPO/tests/asterisk/recording.py" "$REC/calls"
apply_conf recording-off
sudo python3 "$REPO/tests/asterisk/recording.py" "$REC/calls" off

step "survey after a call in a queue: who gets it, what they hear, and the queue log"
prompts="$(mktemp -d)"
python3 "$REPO/tests/asterisk/survey.py" sounds "$prompts"
chmod -R a+rX "$prompts"
docker exec "$NAME" mkdir -p /var/lib/asterisk/sounds/rpbx/voices/xx_test
docker cp -q "$prompts/." "$NAME:/var/lib/asterisk/sounds/rpbx/voices/xx_test/"
apply_conf survey
sleep 2
sudo python3 "$REPO/tests/asterisk/survey.py" "$REC/calls" \
  docker exec -e PGPASSWORD=ci-db-password "$PG" psql -h 127.0.0.1 -p 5482 -U rpbx -d rpbx -At -F '|' -c

step "who may call an extension: every way to reach it"
apply_conf callers
sleep 2
python3 "$REPO/tests/asterisk/callers.py" \
  docker exec -e PGPASSWORD=ci-db-password "$PG" psql -h 127.0.0.1 -p 5482 -U rpbx -d rpbx -At -F '|' -c

step "phone networks: phones register from two subnets, not from others"
apply_conf networks
test "$(sip_register 1097 Smoke1097Password "" 127.0.1.9)" = source
test "$(sip_register 1097 Smoke1097Password "" 127.0.2.9)" = source
test "$(sip_register 1096 Smoke1096Password "" 127.0.2.10)" = named
# 127.0.0.2 was allowed until now: the reload takes a removed network out of the ACL.
for phone in 127.0.0.2 127.0.3.9; do
  out="$(sip_register 1097 Smoke1097Password "" "$phone" 2>&1 || true)"
  echo "$phone: $out"
  case "$out" in "refused SIP/2.0 403"*|"no answer") ;; *) exit 1 ;; esac
done

step "trunk: a wrong password is rejected by the provider"
# A new auth id (rendered from the credentials) makes Asterisk register again at once.
apply_conf trunk wrong-password-1
wait_registration "Rejected"
rm -rf "$RENDER"

echo "OK: Asterisk smoke test passed"
