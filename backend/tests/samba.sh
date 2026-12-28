#!/bin/sh
# A small Samba server for tests/test_backup_copy_integration.py. Root, in a throw-away machine
# (container or CI runner) only. Then: RPBX_TEST_SMB=127.0.0.1:1445/backups/pbx
set -eu
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends samba >/dev/null
# With systemd the package starts its own server, and a second one does not start next to it.
systemctl stop smbd nmbd >/dev/null 2>&1 || true
root=/srv/rpbx-smb
mkdir -p "$root" /run/samba
mount -t tmpfs -o size=20m tmpfs "$root" 2>/dev/null || echo "samba.sh: no small disk" >&2
useradd --no-create-home --shell /usr/sbin/nologin nas 2>/dev/null || true
mkdir -p "$root/pbx"
chown -R nas "$root"
printf 'target-password\ntarget-password\n' | smbpasswd -s -a nas >/dev/null
cat > /tmp/rpbx-smb.conf <<CONF
[global]
  smb ports = 1445
  bind interfaces only = yes
  interfaces = lo
  server role = standalone server
  server min protocol = SMB3
  disable netbios = yes
[backups]
  path = $root
  read only = no
  valid users = nas
CONF
smbd -D -s /tmp/rpbx-smb.conf
for _ in 1 2 3 4 5 6 7 8 9 10; do  # listening on 1445 (hex 05A5)?
  grep -qs ':05A5 [0-9A-F:]* 0A' /proc/net/tcp && exit 0
  sleep 1
done
echo "samba.sh: Samba does not listen" >&2
cat /var/log/samba/log.smbd >&2 || true
exit 1
