#!/usr/bin/env bash
# The setup wizard in a real browser, on a new device each time: English and Persian, desktop
# and mobile. Needs Docker only. Usage: tests/setup/run.sh API_IMAGE WEB_IMAGE
#
# Starts its own small installation (containers, network and volume rpbx_setup*), without open
# ports and apart from a RaushPBX that may run on the same machine. The browser comes from
# another address than the server, as in real use, so it needs HTTPS and the management networks.
# Screenshots: tests/setup/out.
set -euo pipefail

API="${1:?usage: run.sh API_IMAGE WEB_IMAGE}"
WEB="${2:?usage: run.sh API_IMAGE WEB_IMAGE}"
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
out="$here/out"
backup="$(mktemp -d)"
password="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')"

clean() {
  docker rm -f -v rpbx_setup_{web,api,redis,db} >/dev/null 2>&1 || true
  docker volume rm rpbx_setup_tls rpbx_setup_backups >/dev/null 2>&1 || true
  docker network rm rpbx_setup >/dev/null 2>&1 || true
}
trap 'clean; rm -rf "$backup"' EXIT
clean
mkdir -p "$out"

docker build -q -t rpbx/setup-test "$here" >/dev/null
docker network create rpbx_setup >/dev/null
docker volume create rpbx_setup_tls >/dev/null
docker volume create rpbx_setup_backups >/dev/null
subnet="$(docker network inspect rpbx_setup -f '{{(index .IPAM.Config 0).Subnet}}')"
docker run --rm --name rpbx_setup_api --user 0 -v rpbx_setup_tls:/tls -v rpbx_setup_backups:/backups --entrypoint sh "$API" -c \
  'mkdir -p /tls/ca /tls/server && chown -R 2001:2001 /tls /backups && chmod 750 /tls /tls/server && chmod 700 /tls/ca'

# One network namespace for the four, as on a real server.
docker run -d --name rpbx_setup_db --network rpbx_setup --hostname rpbx-setup \
  --tmpfs /var/lib/postgresql/data -e POSTGRES_USER=rpbx -e POSTGRES_DB=rpbx \
  -e POSTGRES_PASSWORD="$password" postgres:17-alpine >/dev/null
docker run -d --name rpbx_setup_redis --network container:rpbx_setup_db redis:8-alpine >/dev/null
for _ in $(seq 60); do
  docker exec rpbx_setup_db pg_isready -q -h 127.0.0.1 -U rpbx && break
  sleep 0.5
done
docker run -d --name rpbx_setup_api --network container:rpbx_setup_db --restart unless-stopped \
  -v rpbx_setup_tls:/tls -v rpbx_setup_backups:/backups -e RPBX_BACKUP_DIR=/backups \
  -e RPBX_DATABASE_URL="postgresql+asyncpg://rpbx:$password@127.0.0.1:5432/rpbx" \
  -e RPBX_REDIS_URL=redis://127.0.0.1:6379/0 -e RPBX_SECRET_KEY="$password$password" \
  -e RPBX_LAN_CIDR="$subnet" -e RPBX_PANEL_HTTPS=on -e RPBX_TLS_DIR=/tls \
  -e RPBX_TEST_INSTALLATION=on "$API" >/dev/null
docker run -d --name rpbx_setup_web --network container:rpbx_setup_db --cap-drop ALL \
  --cap-add NET_BIND_SERVICE --group-add 2001 -e RPBX_PANEL_HTTPS=on \
  --mount type=volume,src=rpbx_setup_tls,dst=/etc/rpbx-tls,volume-subpath=server,readonly "$WEB" >/dev/null
address="$(docker inspect rpbx_setup_db -f '{{.NetworkSettings.Networks.rpbx_setup.IPAddress}}')"
for i in $(seq 60); do  # the certificate comes first, then the web server opens 443
  docker exec rpbx_setup_web wget -q --no-check-certificate -O /dev/null https://127.0.0.1/ 2>/dev/null && break
  [ "$i" -lt 60 ] || { echo "the panel does not answer" >&2; docker logs rpbx_setup_web; exit 1; }
  sleep 1
done

# A new device again; prints its setup code.
new_device() {
  for _ in $(seq 60); do
    if docker exec rpbx_setup_db psql -q -U rpbx -d rpbx -c \
      'TRUNCATE users, audit_log RESTART IDENTITY CASCADE; DELETE FROM app_settings' \
      >/dev/null 2>&1; then
      docker exec rpbx_setup_api rpbx-admin setup-code
      return
    fi
    sleep 0.5
  done
  echo "the database is not ready" >&2
  docker logs rpbx_setup_api >&2
  return 1
}

browser() {
  docker run --rm --name rpbx_setup_browser --network rpbx_setup --shm-size 512m \
    -v "$here:/test:ro" -v "$repo/frontend/locales:/locales:ro" -v "$out:/out" \
    -v "$backup:/backup:ro" -e SETUP_URL="https://$address" -e SETUP_CODE="$code" \
    -e SETUP_SUBNET="$subnet" -e SETUP_LANGUAGE="$language" -e SETUP_SCREEN="$screen" \
    -e SETUP_PASSWORD="${admin:-}" rpbx/setup-test python "/test/$1"
}

failed=0
for language in en fa; do
  for screen in desktop mobile; do
    code="$(new_device)"
    browser wizard.py || failed=1
  done
done

# Another new device takes everything from a backup of the last one, then restores it in the panel.
admin="$(docker exec rpbx_setup_api rpbx-admin set-password admin | tail -1 | awk '{print $NF}')"
echo "browser test pass phrase" | docker exec -i rpbx_setup_api rpbx-admin backup --passphrase-stdin
docker cp -q rpbx_setup_api:/backups/. "$backup"
docker exec rpbx_setup_api sh -c 'rm /backups/raushpbx-*'
for language in en fa; do
  screen=desktop
  [ "$language" = en ] || screen=mobile
  code="$(new_device)"
  browser restore.py || failed=1
  docker exec rpbx_setup_api sh -c 'rm -f /backups/raushpbx-*'
done
# A backup with the saved pass phrase, restored completely on a second device with another key.
docker run --rm -i --name rpbx_setup_restore --network container:rpbx_setup_db \
  -e RPBX_DATABASE_URL="postgresql+asyncpg://rpbx:$password@127.0.0.1:5432/rpbx" \
  -e RPBX_REDIS_URL=redis://127.0.0.1:6379/1 "$API" python - <"$here/full_restore.py" || failed=1
[ "$failed" = 0 ] || { docker logs --tail 40 rpbx_setup_api; exit 1; }
echo "setup wizard and restore: all passed"
