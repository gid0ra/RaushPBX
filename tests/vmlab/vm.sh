#!/usr/bin/env bash
# Runs inside the container rpbx_isolab (started by lab.sh): a private network and one VM.
# Root only prepares the network; QEMU and the viewers run as the user who called lab.sh.
set -euo pipefail

: "${LAB_UID:?}" "${LAB_GID:?}" "${LAB_KVM_GID:?}" "${LAB_FIRMWARE:?}" "${LAB_NET:?}"
: "${LAB_CPUS:?}" "${LAB_MEMORY_MB:?}" "${LAB_HOST_NETS:?}"
VM_IP=10.77.0.10
VM_MAC=52:54:00:77:00:10

# ssh (docker exec) needs a name for the user id.
getent passwd "$LAB_UID" >/dev/null || echo "lab:x:$LAB_UID:$LAB_GID::/tmp:/bin/sh" >> /etc/passwd

as_user() { setpriv --reuid "$LAB_UID" --regid "$LAB_GID" --groups "$LAB_KVM_GID" -- "$@"; }

# --- network: bridge br0 in this container's own network namespace -------------------------------
ip link add br0 type bridge
ip addr add 10.77.0.1/24 dev br0
ip link set br0 up
ip tuntap add dev tap0 mode tap user "$LAB_UID"
ip link set tap0 master br0 up

dns=(--no-resolv)
gateway=(--dhcp-option=3)                 # offline: no default route, no DNS answers
if [ "$LAB_NET" = online ]; then
  dns=()
  gateway=("--dhcp-option=3,10.77.0.1")
fi
nft -f - <<NFT
table ip lab {
  # Private ranges, and the host's own addresses and networks whatever they are.
  set closed {
    type ipv4_addr; flags interval; auto-merge;
    elements = { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12,
                 192.168.0.0/16, 224.0.0.0/3, $LAB_HOST_NETS }
  }
  chain input {
    type filter hook input priority filter; policy accept;
    iifname "br0" ct state established,related accept
    iifname "br0" udp dport { 53, 67 } accept
    iifname "br0" tcp dport 53 accept
    iifname "br0" drop
  }
  # Online: the internet only, never the networks of the host or its LAN.
  chain forward {
    type filter hook forward priority filter; policy drop;
    oifname "br0" ct state established,related accept
    ip daddr @closed drop
    iifname "br0" oifname "eth0" accept
  }
  chain postrouting {
    type nat hook postrouting priority srcnat;
    oifname "eth0" masquerade
  }
}
NFT
dnsmasq --user=root --conf-file=/dev/null --interface=br0 --except-interface=lo --bind-interfaces \
  --no-hosts --no-ping --dhcp-leasefile=/run/dnsmasq.leases --pid-file=/run/dnsmasq.pid \
  --dhcp-range=10.77.0.100,10.77.0.199,12h --dhcp-host="$VM_MAC,$VM_IP" \
  "${dns[@]}" "${gateway[@]}"

# --- VM ------------------------------------------------------------------------------------------
firmware=()
if [ "$LAB_FIRMWARE" = uefi ]; then
  [ -f /lab/vm/efivars.fd ] || as_user cp /usr/share/OVMF/OVMF_VARS_4M.fd /lab/vm/efivars.fd
  firmware=(-drive "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd"
            -drive "if=pflash,format=raw,file=/lab/vm/efivars.fd")
fi
as_user rm -f /lab/run/vnc.sock /lab/run/screen.sock /lab/run/panel.sock /lab/run/monitor.sock
# The serial console goes to the container's log, which Docker keeps small (lab.sh: --log-opt).
as_user qemu-system-x86_64 -name rpbx-lab -machine q35,accel=kvm -cpu host \
  -smp "$LAB_CPUS" -m "$LAB_MEMORY_MB" "${firmware[@]}" \
  -drive file=/lab/vm/disk.qcow2,if=virtio,format=qcow2,discard=unmap \
  -drive file=/lab/vm/seed.iso,media=cdrom,readonly=on \
  -netdev tap,id=lan,ifname=tap0,script=no,downscript=no \
  -device virtio-net-pci,netdev=lan,mac="$VM_MAC" \
  -device virtio-rng-pci -vga std -display none \
  -object secret,id=vnc,file=/lab/vm/screen-password \
  -vnc unix:/lab/run/vnc.sock,password-secret=vnc \
  -serial stdio -monitor unix:/lab/run/monitor.sock,server,nowait </dev/null &
qemu=$!

# --- viewers: Unix sockets for the SSH tunnel, no TCP port outside this container -----------------
as_user websockify --web /usr/share/novnc --unix-target /lab/run/vnc.sock 127.0.0.1:6080 \
  >/dev/null 2>&1 &
as_user socat UNIX-LISTEN:/lab/run/screen.sock,fork,mode=600 TCP:127.0.0.1:6080 &
as_user socat UNIX-LISTEN:/lab/run/panel.sock,fork,mode=600 "TCP:$VM_IP:443" 2>/dev/null &

# docker stop: press the VM's power button and wait for it.
trap 'echo system_powerdown | as_user socat - UNIX-CONNECT:/lab/run/monitor.sock >/dev/null || true' TERM
while kill -0 "$qemu" 2>/dev/null; do wait "$qemu" || true; done
