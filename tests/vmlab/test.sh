#!/usr/bin/env bash
# Checks the lab itself: tests/vmlab/test.sh. Replaces the VM; stops it at the end.
set -uo pipefail
LAB_SH="$(cd "$(dirname "$0")" && pwd)/lab.sh"
LAB="${RPBX_LAB_DIR:-$HOME/rpbx-isolab}"
fails=0
check() { # name, command...
  if "${@:2}" >/dev/null 2>&1; then echo "PASS  $1"; else echo "FAIL  $1"; fails=$((fails + 1)); fi
}
refuse() { ! "$@"; }
ports() { ss -Htuln | awk '{print $1, $5}' | sort -u; }
vm() { "$LAB_SH" ssh "$@" </dev/null; }
reach() { vm "timeout 5 bash -c '</dev/tcp/$1/$2'"; }
same_ports() { [ "$before" = "$(ports)" ]; }
no_published_port() { [ -z "$(docker port rpbx_isolab)" ]; }
screen_page() { curl -fsS --unix-socket "$LAB/run/screen.sock" http://lab/vnc.html | grep -i novnc; }
# RFB: version, then the offered security types: exactly one, 2 = password.
screen_password() {
  docker exec -u "$(id -u):$(id -g)" rpbx_isolab sh -c '(printf "RFB 003.008\n"; sleep 1) | socat -t2 - UNIX-CONNECT:/lab/run/vnc.sock' |
    tail -c +13 | od -An -tu1 | grep -E '^ +1 +2$'
}
small_log() {
  docker logs rpbx_isolab 2>&1 | grep 'rpbx-lab ttyS0' &&
    [ "$(docker inspect -f '{{index .HostConfig.LogConfig.Config "max-size"}} {{index .HostConfig.LogConfig.Config "max-file"}}' rpbx_isolab)" = "5m 2" ] &&
    [ -z "$(find "$LAB/run" -type f)" ]
}
host_ip="$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')"
docker_ip="$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')"

"$LAB_SH" down
before="$(ports)"

check "a disk over the limit is refused" refuse "$LAB_SH" up --disk 36
check "an unknown option is refused" refuse "$LAB_SH" up --nonsense

echo "--- BIOS, offline"
check "VM starts" "$LAB_SH" up --bios --offline
check "a second start is refused" refuse "$LAB_SH" up
check "Debian 13" vm "grep -q '^VERSION_ID=\"13\"' /etc/os-release"
check "booted with BIOS" vm "test ! -d /sys/firmware/efi"
check "disk has the asked size" vm "test \$(lsblk -bdno SIZE /dev/vda) = $((20 * 1024 ** 3))"
check "no internet by address" refuse reach 1.1.1.1 443
check "no DNS" refuse vm "getent hosts deb.debian.org"
check "the host is not reachable" refuse reach "$host_ip" 22
check "host ports unchanged" same_ports
check "the container publishes no port" no_published_port
check "the screen asks for a password" screen_password
check "the serial console goes to a log of limited size" small_log
check "screen page through the Unix socket" screen_page
check "a file is written" vm "echo kept > marker; sync"
check "clean shutdown" "$LAB_SH" down
check "--keep starts the same VM again" "$LAB_SH" up --bios --offline --keep
check "its file is still there" vm "grep -q kept marker"
"$LAB_SH" down

echo "--- UEFI, online"
check "VM starts" "$LAB_SH" up --uefi --online
check "it is a new VM" vm "test ! -e marker"
check "booted with UEFI" vm "test -d /sys/firmware/efi"
check "the internet works" reach deb.debian.org 443
check "the host's LAN address is not reachable" refuse reach "$host_ip" 22
check "Docker's host address is not reachable" refuse reach "$docker_ip" 22
check "host ports unchanged" same_ports
"$LAB_SH" down

echo "failed: $fails"
[ "$fails" = 0 ]
