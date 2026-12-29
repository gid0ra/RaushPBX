#!/usr/bin/env bash
# End-to-end test of a running RaushPBX, on the PBX host itself. See tests/e2e/README.md.
#
#   tests/e2e/run.sh            calls and panel; Asterisk is not restarted
#   tests/e2e/run.sh calls      calls only (items 1-7); more arguments go to pytest (-k ...)
#   tests/e2e/run.sh restart    restart all rpbx_* containers, then check (item 8); not during a call
#   tests/e2e/run.sh ui         panel only (items 9-11)
#   E2E_KEEP_DATA=1 ...         keep the test data (extensions 1900-1919, call records etc.) afterwards
#
# Needs: Docker, the rpbx_* containers up, in .env: RPBX_SELFTEST_PASSWORD,
# RPBX_SELFTEST_OPERATOR_PASSWORD (users selftest / selftest-op), RPBX_AMI_PASSWORD.
# Only touches: test data through the panel API, containers rpbx_e2e and rpbx_trunksim, and
# (restart) the rpbx_* containers of compose project rpbx. Calls go only to rpbx_trunksim.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
WHAT="${1:-all}"
IMAGE=rpbx/e2e:dev
OUT="$REPO/tests/e2e/out"
ENV_FILE="${RPBX_ENV_FILE:-$REPO/.env}"

env_value() { grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2-; }
for key in RPBX_SELFTEST_PASSWORD RPBX_SELFTEST_OPERATOR_PASSWORD RPBX_AMI_PASSWORD RPBX_LAN_CIDR; do
  [ -n "$(env_value "$key")" ] || { echo "missing $key in $ENV_FILE" >&2; exit 2; }
done

# The PBX's LAN address (as rpbx_prov finds it): RPBX_PBX_ADDRESS, else the address in RPBX_LAN_CIDR.
PBX="$(env_value RPBX_PBX_ADDRESS || true)"
if [ -z "$PBX" ]; then
  PBX="$(python3 - "$(env_value RPBX_LAN_CIDR)" <<'PY'
import ipaddress, subprocess, sys
net = ipaddress.ip_network(sys.argv[1], strict=False)
for line in subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True).stdout.splitlines():
    addr = ipaddress.ip_interface(line.split()[3])
    if addr.ip in net:
        print(addr.ip); break
PY
)"
fi
[ -n "$PBX" ] || { echo "PBX LAN address not found" >&2; exit 2; }

ASTERISK_IMAGE="$(docker inspect rpbx_asterisk --format '{{.Config.Image}}')"
# Everything temporary lives under one private directory (mktemp -d makes it 0700), so other users
# of the host can neither read the simulator's AMI secret nor plant links in the shared folder. The
# containers get the folders inside it as bind mounts and do not need the parent.
PRIV="$(mktemp -d /tmp/rpbx-e2e.XXXXXX)"
SHARED="$PRIV/shared"
SIMCONF="$PRIV/sim"
SIM_SECRET="$(head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 20)"
# Results of an earlier run go first (some files may belong to root: remove them in a container).
if [ -d "$OUT" ]; then
  docker run --rm --name rpbx_e2e_clean --user 0 --entrypoint sh -v "$OUT:/out" "$ASTERISK_IMAGE" \
    -c 'rm -rf /out/* /out/.[!.]*' >/dev/null
fi
mkdir -p "$OUT" "$SHARED/work" "$SIMCONF"
FAILED=""  # the steps that failed; every step still runs, the exit code says it at the end
chmod 0777 "$SHARED" "$SHARED/work"  # written by asterisk (simulator) and root (runner)
STATS_PID=""

cleanup() {
  [ -n "$STATS_PID" ] && kill "$STATS_PID" 2>/dev/null || true
  docker rm -f rpbx_e2e rpbx_trunksim >/dev/null 2>&1 || true
  # The runner writes as root: give the results to the user who ran this script.
  docker run --rm --name rpbx_e2e_clean --user 0 --entrypoint sh -v "$OUT:/out" "$ASTERISK_IMAGE" \
    -c "chown -R $(id -u):$(id -g) /out" >/dev/null 2>&1 || true
  # Recordings were written by other users (asterisk, the runner): remove them as root.
  docker run --rm --name rpbx_e2e_clean --user 0 --entrypoint sh -v "$SHARED:/shared" "$ASTERISK_IMAGE" \
    -c 'rm -rf /shared/* /shared/.[!.]*' >/dev/null 2>&1 || true
  rm -rf "$PRIV"
}
trap cleanup EXIT

echo "--- image $IMAGE"
docker build -q -t "$IMAGE" "$REPO/tests/e2e" >/dev/null

echo "--- trunk simulator rpbx_trunksim (127.0.0.1:5090, AMI 127.0.0.1:5091)"
cp "$REPO"/tests/trunksim/*.conf "$SIMCONF/"
cp "$REPO/tests/e2e/trunksim/extensions.conf" "$SIMCONF/extensions.conf"
cat > "$SIMCONF/manager.conf" <<CONF
[general]
enabled = yes
bindaddr = 127.0.0.1
port = 5091

[e2e]
secret = $SIM_SECRET
read = all
write = originate
deny = 0.0.0.0/0.0.0.0
permit = 127.0.0.1/255.255.255.255
CONF
chmod -R a+rX "$SIMCONF"
docker rm -f rpbx_trunksim >/dev/null 2>&1 || true
docker run -d --name rpbx_trunksim --network host \
  -v "$SIMCONF:/etc/asterisk:ro" -v "$SHARED:/shared" \
  --entrypoint /usr/bin/tini "$ASTERISK_IMAGE" -- sh -c \
  'mkdir -p /var/lib/asterisk/db /var/log/asterisk /var/spool/asterisk /var/run/asterisk /var/cache/asterisk &&
   chown -R asterisk:asterisk /var/lib/asterisk/db /var/log/asterisk /var/spool/asterisk /var/run/asterisk /var/cache/asterisk &&
   exec asterisk -f -vvv' >/dev/null
for _ in $(seq 1 60); do
  docker exec rpbx_trunksim asterisk -rx "core waitfullybooted" >/dev/null 2>&1 && break
  sleep 1
done

# CPU and memory of Asterisk, one sample a second (item 7).
( while true; do
    docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' rpbx_asterisk 2>/dev/null \
      | sed "s/^/$(date +%s) /" >> "$SHARED/stats.log" || true
    sleep 1
  done ) &
STATS_PID=$!

runner() {  # runner <results name> <pytest args...>
  local name="$1"; shift
  docker rm -f rpbx_e2e >/dev/null 2>&1 || true
  # Secrets go to the container through the environment of docker itself, never on its command line.
  E2E_ADMIN_PASSWORD="$(env_value RPBX_SELFTEST_PASSWORD)" \
  E2E_OPERATOR_PASSWORD="$(env_value RPBX_SELFTEST_OPERATOR_PASSWORD)" \
  E2E_AMI_SECRET="$(env_value RPBX_AMI_PASSWORD)" E2E_SIM_AMI_SECRET="$SIM_SECRET" \
  docker run --rm --name rpbx_e2e --network host --init \
    -v "$REPO/tests/e2e:/e2e:ro" -v "$REPO/frontend/locales:/locales:ro" \
    -v "$OUT:/out" -v "$SHARED:/shared" \
    -e E2E_PBX_ADDRESS="$PBX" -e E2E_SHARED=/shared -e E2E_OUT=/out -e E2E_LOCALES=/locales \
    -e E2E_RESULTS="$name" \
    -e E2E_ADMIN_USER=selftest -e E2E_ADMIN_PASSWORD \
    -e E2E_OPERATOR_USER=selftest-op -e E2E_OPERATOR_PASSWORD \
    -e E2E_AMI_SECRET -e E2E_SIM_AMI_SECRET \
    -e E2E_KEEP_DATA="${E2E_KEEP_DATA:-0}" -e E2E_REUSE_DATA="${E2E_REUSE_DATA:-0}" \
    -e E2E_PHASE="${E2E_PHASE:-}" \
    "$IMAGE" python -m pytest -p no:cacheprovider -q -rA "$@" || FAILED="$FAILED $name"
  [ -s "$OUT/$name.json" ] || FAILED="$FAILED $name(no-results)"
}

# A restart cuts every call, also those of real phones on this PBX.
no_calls() {
  local channels
  channels="$(docker exec rpbx_asterisk asterisk -rx 'core show channels count')" || return 1
  grep -q '^0 active channels' <<<"$channels"
}

restart_all() {
  echo "--- restart all rpbx_* containers of compose project rpbx"
  local names
  if ! no_calls; then
    FAILED="$FAILED restart(active-calls)"
    return
  fi
  names="$(docker ps --filter label=com.docker.compose.project=rpbx --format '{{.Names}}' | grep '^rpbx_' | grep -v '^rpbx_trunksim$' | sort)"
  echo "$names" | tr '\n' ' '; echo
  # shellcheck disable=SC2086
  docker restart $names >/dev/null
  for _ in $(seq 1 120); do
    bad=0
    for n in $names; do
      state="$(docker inspect "$n" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}')"
      [ "$state" = healthy ] || [ "$state" = running ] || bad=1
    done
    [ $bad = 0 ] && break
    sleep 2
  done
  [ $bad = 0 ] || FAILED="$FAILED restart(not-healthy)"
  docker ps --filter label=com.docker.compose.project=rpbx --format '{{.Names}} {{.Status}}' | sort \
    > "$OUT/restart-status.txt"
  cat "$OUT/restart-status.txt"
}

case "$WHAT" in
  calls)
    runner calls e2e/test_10_calls.py e2e/test_20_system.py -m "not after_restart" "${@:2}" ;;
  restart)
    no_calls || { echo "active calls (or Asterisk does not answer): no restart" >&2; exit 4; }
    E2E_KEEP_DATA=1 runner before-restart e2e/test_10_calls.py -k test_register
    restart_all
    E2E_PHASE=after_restart E2E_REUSE_DATA=1 runner restart e2e/test_20_system.py -m after_restart ;;
  ui)
    runner ui e2e/test_30_ui.py "${@:2}" ;;
  all)
    [ $# -le 1 ] || { echo "more arguments only with calls or ui" >&2; exit 2; }
    E2E_KEEP_DATA=1 runner calls e2e/test_10_calls.py e2e/test_20_system.py -m "not after_restart"
    E2E_REUSE_DATA=1 runner ui e2e/test_30_ui.py ;;
  *) echo "usage: $0 [all|calls|restart|ui]" >&2; exit 2 ;;
esac

# The calls of the tests do not belong in the reports of this PBX. What is removed is kept in out/.
if [ "${E2E_KEEP_DATA:-0}" != 1 ]; then
  docker exec -i rpbx_api python - --delete < "$REPO/tests/e2e/clean_calls.py" \
    > "$OUT/removed-calls.json" || FAILED="$FAILED clean-calls"
fi

docker run --rm --name rpbx_e2e --network none -v "$REPO/tests/e2e:/e2e:ro" -v "$OUT:/out" \
  "$IMAGE" python -m e2e.report /out || FAILED="$FAILED report"
[ -s "$OUT/results.md" ] || FAILED="$FAILED report(no-results.md)"
echo "results: $OUT/results.md"
if [ -n "$FAILED" ]; then
  echo "FAILED:$FAILED" >&2
  exit 1
fi
echo "all passed"
