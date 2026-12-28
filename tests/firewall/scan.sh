#!/usr/bin/env bash
# The host firewall (deploy/firewall) on a real system. Runs as root INSIDE the test lab's virtual
# machine (tests/vmlab) with a running RaushPBX that has the host service; never anywhere else.
# Three neighbours in their own networks scan every port over IPv4 and IPv6.
set -euo pipefail
[ "$(hostname)" = rpbx-lab ] || { echo "only in the test lab" >&2; exit 1; }
home="${1:?usage: scan.sh DIRECTORY-WITH-.env}"
lab=10.77.0.0/24                       # the lab's own way in
fail=0
check() { if [ "$2" = "$3" ]; then echo "ok    $1"; else echo "FAIL  $1: expected '$2', got '$3'"; fail=1; fi; }
admin() { docker exec rpbx_api rpbx-admin "$@" </dev/null; }
elements() { nft -j list set inet rpbx "$1" | python3 -c '
import json, sys
s = next(x["set"] for x in json.load(sys.stdin)["nftables"] if "set" in x)
print(",".join(sorted("%s/%s" % (e["prefix"]["addr"], e["prefix"]["len"]) for e in [x.get("elem", {}).get("val", x) if "elem" in x else x for x in s.get("elem", [])])))'; }

command -v nmap >/dev/null || apt-get install -y -qq nmap >/dev/null 2>&1
cleanup() { for n in 1 2 3; do ip netns del "net$n" 2>/dev/null || true; done; }
trap cleanup EXIT
cleanup
for n in 1 2 3; do                     # 1 phones, 2 management, 3 somebody else
  ip netns add "net$n"
  ip link add "lab$n" type veth peer name eth0 netns "net$n"
  ip addr add "10.90.$n.1/24" dev "lab$n"
  ip -6 addr add "fd90:$n::1/64" dev "lab$n" nodad
  ip link set "lab$n" up
  ip -n "net$n" addr add "10.90.$n.2/24" dev eth0
  ip -n "net$n" -6 addr add "fd90:$n::2/64" dev eth0 nodad
  ip -n "net$n" link set eth0 up
  ip -n "net$n" link set lo up
done
sysctl -q net.ipv4.icmp_ratelimit=0 net.ipv4.icmp_msgs_per_sec=1000000 net.ipv4.icmp_msgs_burst=100000 \
  net.ipv6.icmp.ratelimit=0

# An installation that is there already: neither preparing the host nor the host service (both
# are part of an update) turns the firewall on.
systemctl disable -q --now rpbx-firewall.service rpbx-firewall-providers.{timer,path} 2>/dev/null || true
rm -f /etc/rpbx/{rpbx,sets}.nft
nft delete table inet rpbx 2>/dev/null || true
script -qec "$home/deploy/prepare-host.sh" /dev/null >/dev/null
"$home/deploy/hostd/install.sh" --updated >/dev/null 2>&1
check "an update does not turn it on" "" "$(nft list tables | grep rpbx || true)"

admin set-networks phone 10.90.1.0/24 >/dev/null
admin set-networks management 10.90.2.0/24 "$lab" >/dev/null

"$home/deploy/firewall/install.sh" --default-drop </dev/null >/dev/null 2>&1 || true
check "on while it is tried" 1 "$(nft list tables | grep -c rpbx)"
sleep 63
check "gone without a confirmation" "" "$(nft list tables | grep rpbx || true)"
"$home/deploy/firewall/install.sh" --default-drop --yes >/dev/null
check "networks from the panel" "10.77.0.0/24,10.90.2.0/24 10.90.1.0/24" "$(elements managers) $(elements phones)"

# A management list that is tried in the panel: open within seconds, closed when not confirmed.
password="$(admin set-password admin | tail -1 | awk '{print $NF}')"
jar="$(mktemp)"
curl -sf -c "$jar" -H 'Content-Type: application/json' -o /dev/null http://127.0.0.1:8480/api/auth/login \
  -d "{\"username\": \"admin\", \"password\": \"$password\"}"
curl -sf -b "$jar" -X PUT -H 'Content-Type: application/json' -o /dev/null http://127.0.0.1:8480/api/settings/networks \
  -d "{\"phone\": [\"10.90.1.0/24\"], \"management\": [\"10.90.2.0/24\", \"$lab\", \"10.90.3.0/24\"]}"
sleep 10
check "a tried network is open" "10.77.0.0/24,10.90.2.0/24,10.90.3.0/24" "$(elements tried)"
check "but not saved for the next start" "" "$(grep 10.90.3 /etc/rpbx/sets.nft || true)"
docker stop -t 5 rpbx_api >/dev/null  # it closes even if the panel is gone
sleep 72
check "and closed after its time" "- 10.77.0.0/24,10.90.2.0/24" "-$(elements tried) $(elements managers)"
docker start rpbx_api >/dev/null

# A confirmed one stays.
for _ in $(seq 60); do curl -sf -o /dev/null http://127.0.0.1:8480/api/health && break; sleep 1; done
put() {
  curl -sf -b "$jar" -X PUT -H 'Content-Type: application/json' http://127.0.0.1:8480/api/settings/networks \
    -d "{\"phone\": [\"10.90.1.0/24\"], \"management\": [\"10.90.2.0/24\", \"$lab\"$1]}"
}
confirm() {
  python3 -c 'import json, sys; print(json.dumps({"id": json.load(sys.stdin)["pending"]["id"]}))' |
    curl -sf -b "$jar" -H 'Content-Type: application/json' -o /dev/null http://127.0.0.1:8480/api/settings/networks/confirm -d @-
}
put ', "10.90.3.0/24"' | confirm
sleep 10
check "a confirmed network stays" "- 10.77.0.0/24,10.90.2.0/24,10.90.3.0/24" "-$(elements tried) $(elements managers)"
put "" | confirm
sleep 10
rm -f "$jar"

# With the PBX stopped every port that is let through answers "closed"; a dropped one is silent.
docker ps -q --filter name=rpbx_ | xargs docker stop -t 20 >/dev/null
scan() {  # NET ADDRESS [-6]: the ports that are let through
  ip netns exec "net$1" nmap ${3:-} -n -Pn -sS -sU -p "T:1-65535,U:1-65535" -T5 --min-rate 8000 \
    --max-retries 2 -oX - "$2" | python3 -c '
import re, sys, xml.etree.ElementTree as E
out = {"tcp": [], "udp": []}
root = E.parse(sys.stdin).getroot()
for p in root.iter("port"):
    if p.find("state").get("state") in ("open", "closed"):
        out[p.get("protocol")].append(int(p.get("portid")))
for x in root.iter("extraports"):
    if x.get("state") in ("open", "closed"):
        for r in x.iter("extrareasons"):
            for part in r.get("ports", "").split(","):
                a, _, b = part.partition("-")
                out[r.get("proto")] += range(int(a), int(b or a) + 1)
def short(ports):
    text, ports = [], sorted(set(ports))
    while ports:
        n = 1
        while n < len(ports) and ports[n] == ports[0] + n: n += 1
        text.append(str(ports[0]) if n == 1 else f"{ports[0]}-{ports[n-1]}")
        ports = ports[n:]
    return ",".join(text) or "none"
print("tcp", short(out["tcp"]), "udp", short(out["udp"]))'
}
for n in 1 2 3; do (scan "$n" "10.90.$n.1" > "/tmp/scan4.$n"; scan "$n" "fd90:$n::1" -6 > "/tmp/scan6.$n") & done
wait
check "phone network" "tcp 5060,8485 udp 69,5060,10000-10999" "$(cat /tmp/scan4.1)"
check "management network" "tcp 22,80,443 udp none" "$(cat /tmp/scan4.2)"
check "third network" "tcp none udp none" "$(cat /tmp/scan4.3)"
for n in 1 2 3; do check "IPv6 from network $n" "tcp none udp none" "$(cat "/tmp/scan6.$n")"; done
# The same scan without the firewall, so that "none" above means something.
nft delete table inet rpbx
# (UDP 5355 is the resolver of this machine; it listens and does not answer.)
check "scan without the firewall" "tcp 1-65535 udp 1-5354,5356-65535" "$(scan 3 10.90.3.1)"
systemctl restart rpbx-firewall.service
check "after a restart, before the panel runs" "10.77.0.0/24,10.90.2.0/24 10.90.1.0/24" "$(elements managers) $(elements phones)"
docker ps -aq --filter name=rpbx_ | xargs docker start >/dev/null
for _ in $(seq 60); do admin list-networks phone >/dev/null 2>&1 && break; sleep 1; done
admin set-networks phone "$lab" >/dev/null
admin set-networks management "$lab" >/dev/null
exit $fail
