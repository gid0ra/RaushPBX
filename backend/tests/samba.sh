#!/bin/sh
# A small Samba server for tests/test_backup_copy_integration.py. Root, in a throw-away machine
# (container or CI runner) only. Then: RPBX_TEST_SMB=127.0.0.1:1445/backups/pbx
set -eu
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends samba >/dev/null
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
