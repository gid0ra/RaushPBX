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
password="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')"

clean() {
  docker rm -f -v rpbx_setup_{web,api,redis,db} >/dev/null 2>&1 || true
  docker volume rm rpbx_setup_tls >/dev/null 2>&1 || true
  docker network rm rpbx_setup >/dev/null 2>&1 || true
}
trap clean EXIT
clean
mkdir -p "$out"

docker build -q -t rpbx/setup-test "$here" >/dev/null
docker network create rpbx_setup >/dev/null
docker volume create rpbx_setup_tls >/dev/null
subnet="$(docker network inspect rpbx_setup -f '{{(index .IPAM.Config 0).Subnet}}')"
docker run --rm --name rpbx_setup_api --user 0 -v rpbx_setup_tls:/tls --entrypoint sh "$API" -c \
  'mkdir -p /tls/ca /tls/server && chown -R 2001:2001 /tls && chmod 750 /tls /tls/server && chmod 700 /tls/ca'

# One network namespace for the four, as on a real server.
docker run -d --name rpbx_setup_db --network rpbx_setup --hostname rpbx-setup \
  --tmpfs /var/lib/postgresql/data -e POSTGRES_USER=rpbx -e POSTGRES_DB=rpbx \
  -e POSTGRES_PASSWORD="$password" postgres:17-alpine >/dev/null
docker run -d --name rpbx_setup_redis --network container:rpbx_setup_db redis:8-alpine >/dev/null
for _ in $(seq 60); do
  docker exec rpbx_setup_db pg_isready -q -h 127.0.0.1 -U rpbx && break
  sleep 0.5
done
docker run -d --name rpbx_setup_api --network container:rpbx_setup_db -v rpbx_setup_tls:/tls \
  -e RPBX_DATABASE_URL="postgresql+asyncpg://rpbx:$password@127.0.0.1:5432/rpbx" \
  -e RPBX_REDIS_URL=redis://127.0.0.1:6379/0 -e RPBX_SECRET_KEY="$password$password" \
  -e RPBX_LAN_CIDR="$subnet" -e RPBX_PANEL_HTTPS=on -e RPBX_TLS_DIR=/tls "$API" >/dev/null
docker run -d --name rpbx_setup_web --network container:rpbx_setup_db --cap-drop ALL \
  --cap-add NET_BIND_SERVICE --group-add 2001 -e RPBX_PANEL_HTTPS=on \
  --mount type=volume,src=rpbx_setup_tls,dst=/etc/rpbx-tls,volume-subpath=server,readonly "$WEB" >/dev/null
address="$(docker inspect rpbx_setup_db -f '{{.NetworkSettings.Networks.rpbx_setup.IPAddress}}')"
for i in $(seq 60); do  # the certificate comes first, then the web server opens 443
  docker exec rpbx_setup_web wget -q --no-check-certificate -O /dev/null https://127.0.0.1/ 2>/dev/null && break
  [ "$i" -lt 60 ] || { echo "the panel does not answer" >&2; docker logs rpbx_setup_web; exit 1; }
  sleep 1
done

failed=0
for language in en fa; do
  for screen in desktop mobile; do
    # A new device again.
    ready=""
    for _ in $(seq 60); do
      docker exec rpbx_setup_db psql -q -U rpbx -d rpbx -c \
        'TRUNCATE users, audit_log RESTART IDENTITY CASCADE; DELETE FROM app_settings' \
        >/dev/null 2>&1 && ready=1 && break
      sleep 0.5
    done
    [ -n "$ready" ] || { echo "the database is not ready" >&2; docker logs rpbx_setup_api; exit 1; }
    code="$(docker exec rpbx_setup_api rpbx-admin setup-code)"
    docker run --rm --name rpbx_setup_browser --network rpbx_setup --shm-size 512m \
      -v "$here:/test:ro" -v "$repo/frontend/locales:/locales:ro" -v "$out:/out" \
      -e SETUP_URL="https://$address" -e SETUP_CODE="$code" -e SETUP_SUBNET="$subnet" \
      -e SETUP_LANGUAGE="$language" -e SETUP_SCREEN="$screen" \
      rpbx/setup-test python /test/wizard.py || failed=1
  done
done
[ "$failed" = 0 ] || { docker logs --tail 40 rpbx_setup_api; exit 1; }
echo "setup wizard: all passed"
