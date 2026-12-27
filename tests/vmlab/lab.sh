#!/usr/bin/env bash
# Throw-away Debian 13 virtual machine for testing RaushPBX. See tests/vmlab/README.md.
#
#   tests/vmlab/lab.sh up [--uefi|--bios] [--offline|--online] [--disk GB] [--keep]
#   tests/vmlab/lab.sh ssh [command...]   shell or command in the VM (user lab, sudo without password)
#   tests/vmlab/lab.sh view [ssh-name]    the SSH tunnel command to see the VM in your browser
#   tests/vmlab/lab.sh status | down | clean
#
# Needs: Docker, /dev/kvm. Uses only the container rpbx_isolab, the image rpbx/isolab:dev and the
# directory RPBX_LAB_DIR (default ~/rpbx-isolab). Opens no port on the host.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
LAB="${RPBX_LAB_DIR:-${HOME:?}/rpbx-isolab}"
NAME=rpbx_isolab
IMAGE=rpbx/isolab:dev
MARKER="$LAB/.rpbx-isolab"          # only a directory with this file is ever emptied

DEBIAN_BUILD=20261217-2695
DEBIAN_FILE="debian-13-generic-amd64-$DEBIAN_BUILD.qcow2"
DEBIAN_URL="https://cloud.debian.org/images/cloud/trixie/$DEBIAN_BUILD/$DEBIAN_FILE"
DEBIAN_SHA512=9f1a8c1fbca490070086a4c815400a9e6da6815aabe14cc855f295177feb51b4d24eb88beeafcd8979231f7b0571b03cea264aa4a1c4eb8e18fcbcf8fb953c96

# Limits: everything in the lab, with the virtual disk at its full size, and what stays free.
MAX_LAB_GB=35
MIN_FREE_GB=20
CPUS=8
MEMORY_GB=10
VM_CPUS=4
VM_MEMORY_MB=4096

die() { echo "lab: $*" >&2; exit 1; }
running() { [ "$(docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null)" = true ]; }

# Refuse when the lab could outgrow its limit or leave too little space, whatever the VM writes.
check_space() { # GB of the virtual disk
  local disk_kb=$(($1 * 1024 * 1024)) used_kb vm_kb=0 free_kb rest_kb
  used_kb="$(du -sk "$LAB" | cut -f1)"
  [ ! -f "$LAB/vm/disk.qcow2" ] || vm_kb="$(du -sk "$LAB/vm/disk.qcow2" | cut -f1)"
  free_kb="$(df -Pk "$LAB" | awk 'NR==2{print $4}')"
  rest_kb=$((used_kb - vm_kb))
  [ $((rest_kb + disk_kb)) -le $((MAX_LAB_GB * 1024 * 1024)) ] ||
    die "a ${1} GB disk would take the lab over its ${MAX_LAB_GB} GB limit"
  [ $((free_kb + vm_kb - disk_kb)) -ge $((MIN_FREE_GB * 1024 * 1024)) ] ||
    die "a ${1} GB disk could leave less than ${MIN_FREE_GB} GB free on the disk of $LAB"
}

in_lab() { docker run --rm --name "${NAME}_tool" --network none -u "$(id -u):$(id -g)" \
  -v "$LAB:/lab" --entrypoint "$1" "$IMAGE" "${@:2}"; }

vm_ssh() {
  local tty=(-i); [ ! -t 0 ] || tty=(-it)
  docker exec "${tty[@]}" -u "$(id -u):$(id -g)" "$NAME" ssh -i /lab/vm/key -o BatchMode=yes \
    -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/lab/vm/known_hosts \
    -o LogLevel=ERROR lab@10.77.0.10 "$@"
}

cmd_up() {
  local firmware=uefi net=offline disk=20 keep=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --uefi|--bios) firmware="${1#--}" ;;
      --offline|--online) net="${1#--}" ;;
      --disk) disk="${2:?--disk needs a size in GB}"; shift ;;
      --keep) keep=1 ;;
      *) die "unknown option: $1" ;;
    esac
    shift
  done
  [[ "$disk" =~ ^[1-9][0-9]*$ ]] || die "--disk: a number of GB"
  [ -e /dev/kvm ] || die "/dev/kvm not found: KVM is needed"
  ! running || die "already running; stop it first: $0 down"
  docker rm "$NAME" >/dev/null 2>&1 || true

  if [ -e "$LAB" ] && [ ! -f "$MARKER" ] && [ -n "$(ls -A "$LAB")" ]; then
    die "$LAB exists and is not a lab directory"
  fi
  mkdir -p "$LAB/cache" "$LAB/vm" "$LAB/run"
  chmod 0700 "$LAB"
  touch "$MARKER"
  if [ -n "$keep" ] && [ -f "$LAB/vm/disk.qcow2" ]; then
    disk="$(cat "$LAB/vm/disk-gb")"
    [ "$firmware" = "$(cat "$LAB/vm/firmware")" ] || die "the kept VM uses another firmware"
  else
    keep=""
  fi
  check_space "$disk"

  docker build -q -t "$IMAGE" "$HERE" >/dev/null
  if [ ! -f "$LAB/cache/$DEBIAN_FILE" ]; then
    echo "lab: downloading Debian 13 ($DEBIAN_BUILD)"
    curl -fsSL -o "$LAB/cache/$DEBIAN_FILE.part" "$DEBIAN_URL"
    echo "$DEBIAN_SHA512  $LAB/cache/$DEBIAN_FILE.part" | sha512sum -c --quiet - ||
      { rm -f "${LAB:?}/cache/$DEBIAN_FILE.part"; die "the download has a wrong checksum"; }
    mv "$LAB/cache/$DEBIAN_FILE.part" "$LAB/cache/$DEBIAN_FILE"
  fi

  if [ -z "$keep" ]; then
    rm -rf "${LAB:?}/vm"
    mkdir -p "$LAB/vm/seed"
    echo "$disk" > "$LAB/vm/disk-gb"
    echo "$firmware" > "$LAB/vm/firmware"
    ssh-keygen -q -t ed25519 -N '' -C rpbx-lab -f "$LAB/vm/key"
    echo "instance-id: lab-$(date +%s)" > "$LAB/vm/seed/meta-data"
    cat > "$LAB/vm/seed/user-data" <<YAML
#cloud-config
hostname: rpbx-lab
ssh_pwauth: false
users:
  - name: lab
    shell: /bin/bash
    sudo: "ALL=(ALL) NOPASSWD:ALL"
    ssh_authorized_keys: ["$(cat "$LAB/vm/key.pub")"]
write_files:
  - path: /etc/systemd/system/getty@tty1.service.d/autologin.conf
    content: |
      [Service]
      ExecStart=
      ExecStart=-/sbin/agetty --autologin lab --noclear %I \$TERM
runcmd:
  - systemctl daemon-reload
  - systemctl restart getty@tty1
YAML
    in_lab xorriso -as mkisofs -quiet -V cidata -J -r -o /lab/vm/seed.iso /lab/vm/seed
    in_lab qemu-img create -q -f qcow2 -b "/lab/cache/$DEBIAN_FILE" -F qcow2 /lab/vm/disk.qcow2 "${disk}G"
  fi

  # The screen logs in by itself, so it needs a password: another web page open in the same browser
  # could otherwise reach it through the tunnel. VNC uses 8 characters.
  [ -s "$LAB/vm/screen-password" ] ||
    (umask 077; openssl rand -hex 32 | tr -dc 'a-f0-9' | head -c 8 > "$LAB/vm/screen-password")

  local host_nets
  host_nets="$({ ip -4 -o addr show | awk '{print $4}'; ip -4 route show scope link | awk '{print $1}'; } |
    grep -E '^[0-9.]+(/[0-9]+)?$' | sort -u | paste -sd,)" || true
  [ -n "$host_nets" ] || die "the host's own networks could not be read"

  local network=none; [ "$net" = offline ] || network=bridge
  docker run -d --name "$NAME" --network "$network" --sysctl net.ipv4.ip_forward=1 \
    --cap-drop ALL --cap-add NET_ADMIN --cap-add NET_RAW --cap-add NET_BIND_SERVICE \
    --cap-add SETUID --cap-add SETGID --security-opt no-new-privileges \
    --device /dev/kvm --device /dev/net/tun \
    --cpus "$CPUS" --memory "${MEMORY_GB}g" --pids-limit 512 --stop-timeout 60 \
    --log-opt max-size=5m --log-opt max-file=2 \
    -e LAB_UID="$(id -u)" -e LAB_GID="$(id -g)" -e LAB_KVM_GID="$(stat -c %g /dev/kvm)" \
    -e LAB_FIRMWARE="$firmware" -e LAB_NET="$net" -e LAB_HOST_NETS="$host_nets" \
    -e LAB_CPUS="$VM_CPUS" -e LAB_MEMORY_MB="$VM_MEMORY_MB" \
    -v "$LAB:/lab" "$IMAGE" >/dev/null

  echo "lab: starting ($firmware, $net, ${disk} GB)"
  for _ in $(seq 1 60); do
    running || { docker logs --tail 20 "$NAME" >&2; die "the VM stopped"; }
    if vm_ssh true </dev/null 2>/dev/null; then
      vm_ssh cloud-init status --wait </dev/null >/dev/null || true
      echo "lab: ready. Shell: $0 ssh   Screen: $0 view"
      return
    fi
    sleep 2
  done
  docker logs --tail 20 "$NAME" >&2 || true
  vm_ssh true </dev/null || true        # shows why
  die "no answer from the VM after 2 minutes"
}

cmd_view() {
  local host="${1:-$(id -un)@$(hostname)}" password
  running || die "not running"
  password="$(cat "$LAB/vm/screen-password")"
  cat <<TXT
1. On your own computer, run this and leave the window open:

   ssh -N -L 127.0.0.1:8490:$LAB/run/screen.sock -L 127.0.0.1:8491:$LAB/run/panel.sock $host

2. Open in your browser:

   Screen of the VM:  http://127.0.0.1:8490/vnc.html#autoconnect=1&resize=scale&password=$password
   Panel in the VM:   https://127.0.0.1:8491/   (only once RaushPBX with HTTPS is installed in it)
TXT
}

cmd_status() {
  if running; then
    echo "running"
    docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$NAME" | grep -E '^LAB_(FIRMWARE|NET)='
  else
    echo "not running"
  fi
  [ ! -d "$LAB" ] || du -sh "$LAB"
}

cmd_down() {
  docker stop "$NAME" >/dev/null 2>&1 || true
  docker rm "$NAME" >/dev/null 2>&1 || true
}

cmd_clean() {
  cmd_down
  docker image rm "$IMAGE" >/dev/null 2>&1 || true
  [ -e "$LAB" ] || return 0
  [ -f "$MARKER" ] || die "$LAB is not a lab directory; nothing deleted"
  rm -rf "${LAB:?}/cache" "${LAB:?}/vm" "${LAB:?}/run"
  rm -f "$MARKER"
  rmdir "$LAB" 2>/dev/null || echo "lab: other files stay in $LAB"
}

case "${1:-}" in
  up|view) c="$1"; shift; "cmd_$c" "$@" ;;
  ssh) shift; running || die "not running"; vm_ssh "$@" ;;
  status|down|clean) "cmd_$1" ;;
  *) sed -n '2,10s/^# \{0,1\}//p' "$0"; exit 2 ;;
esac
