#!/usr/bin/env bash
# The updater on a real system. Runs as root INSIDE the test lab's virtual machine (tests/vmlab),
# never anywhere else: it pretends to be ghcr.io and GitHub, and it cuts the power.
#
#   device.sh prepare            install the real 0.8.0 in /opt/raushpbx and publish the others:
#                                0.9.0 this checkout, 0.9.1 good (new database schema),
#                                0.9.2 broken (its panel does not start), 0.9.3 good
#   device.sh update VERSION     one update, then show the result
#   device.sh cut STEP VERSION   start an update and reset the machine in this step
#   device.sh result             what is running (one line)
#
# Needs the images rpbx/api:wt, rpbx/web:wt (this checkout), rpbx/api:080, rpbx/web:080 (branch
# release/0.8) and rpbx/asterisk:24.0.0, and a checkout around it.
set -euo pipefail
[ "$(hostname)" = rpbx-lab ] || { echo "only in the test lab" >&2; exit 1; }
repo="$(cd "$(dirname "$0")/../.." && pwd)"
site=/srv/rpbx-releases home=/opt/raushpbx data=/var/lib/rpbx-update-test
hub=ghcr.io/gid0ra/raushpbx

image() {  # NAME VERSION BASE, Dockerfile lines on stdin
  { echo "FROM $3"; cat; } | docker build -q -t "$hub-$1:$2" - >/dev/null
  docker push -q "$hub-$1:$2" >/dev/null
  docker inspect "$hub-$1:$2" -f '{{range .RepoDigests}}{{println .}}{{end}}' | grep "^$hub-$1@" |
    sed "s|@|:$2@|" >> "$site/v$2/images.txt"
}

migration() {  # NUMBER BEFORE
  local text
  text="$(printf 'from alembic import op\nrevision = "%s"\ndown_revision = "%s"\ndef upgrade():\n    op.execute("CREATE TABLE lab_%s (id int)")\ndef downgrade():\n    pass\n' "$1" "$2" "$1" | base64 -w0)"
  echo "RUN echo $text | base64 -d > \$(python -c 'import rpbx,os;print(os.path.dirname(rpbx.__file__))')/migrations/versions/$1_lab.py"
}

release() {  # VERSION [broken]
  local v="$1" n from=wt head
  [ "${v%.*}" != 0.8 ] || from=080
  # The lab's own schema changes come after the last real one.
  head="$(docker run --rm --entrypoint python "rpbx/api:$from" -c \
    'import os, rpbx; print(max(f[:4] for f in os.listdir(os.path.dirname(rpbx.__file__) + "/migrations/versions") if f[0] == "0"))')"
  mkdir -p "$site/v$v"
  : > "$site/v$v/images.txt"
  {
    echo "USER root"
    echo "RUN sed -i 's/^Version: .*/Version: $v/' /usr/local/lib/python3.12/site-packages/rpbx-*.dist-info/METADATA"
    n="${v##*.}"
    [ "$n" -lt 1 ] || migration lab1 "$head"
    [ "$n" -lt 2 ] || migration lab2 lab1
    echo "USER rpbx"
  } | image api "$v" "rpbx/api:$from"
  if [ -n "${2:-}" ]; then echo 'ENTRYPOINT ["false"]'; else echo "LABEL v=$v"; fi | image web "$v" "rpbx/web:$from"
  echo "LABEL v=$v" | image asterisk "$v" rpbx/asterisk:24.0.0
  rm -rf "$site/tree"
  mkdir "$site/tree"
  cp -R "$repo/deploy" "$repo/.env.example" "$site/tree/"
  cp "$site/keys-1.json" "$site/tree/deploy/release/keys/"
  sed -i "s/RPBX_VERSION:-[^}]*}/RPBX_VERSION:-$v}/" "$site/tree/deploy/docker-compose.yml"
  git -C "$site/tree" init -q
  git -C "$site/tree" add -A
  git -C "$site/tree" -c user.name=lab -c user.email=lab@localhost commit -q -m "$v"
  (cd "$repo/deploy/release" && python3 - "$site" "$v") <<'PY'
import sys
from pathlib import Path
import maintain
site, version = Path(sys.argv[1]), sys.argv[2]
folder, tree = site / f"v{version}", site / "tree"
bundle = maintain.make_bundle(tree, "HEAD")
images = (folder / "images.txt").read_text()
compose = (tree / "deploy/docker-compose.yml").read_text()
(folder / "deploy.tar.gz").write_bytes(bundle)
(folder / "manifest.json").write_bytes(maintain.make_manifest(version, images, compose, bundle))
PY
  cp "$site/keys-1.json" "$site/v$v/"
  minisign -S -W -s "$site/primary.key" -m "$site/v$v/manifest.json" >/dev/null
  printf '{"tag_name": "v%s", "body": "Release %s of the lab"}' "$v" "$v" > "$site/latest"
}

prepare() {
  apt-get install -y -qq minisign git >/dev/null 2>&1
  docker ps -aq --filter name=rpbx_ --filter name=lab_registry | xargs -r docker rm -f >/dev/null
  rm -rf "$site" "$home" "$data" /etc/rpbx /var/lib/rpbx-update
  mkdir -p "$site/certs" "$home" "$data" /etc/docker/certs.d/ghcr.io
  # ghcr.io is a registry in this machine; GitHub is a small web server.
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 30 -subj /CN=ghcr.io \
    -addext subjectAltName=DNS:ghcr.io -keyout "$site/certs/key" -out "$site/certs/crt" 2>/dev/null
  cp "$site/certs/crt" /etc/docker/certs.d/ghcr.io/ca.crt
  grep -q "ghcr.io" /etc/hosts || echo "127.0.0.2 ghcr.io" >> /etc/hosts
  docker run -d --name lab_registry --restart always -p 127.0.0.2:443:443 -v "$site/certs:/certs:ro" \
    -e REGISTRY_HTTP_ADDR=0.0.0.0:443 -e REGISTRY_HTTP_TLS_CERTIFICATE=/certs/crt \
    -e REGISTRY_HTTP_TLS_KEY=/certs/key registry:3 >/dev/null
  printf '[Service]\nExecStart=/usr/bin/python3 -m http.server -b 127.0.0.1 -d %s 8099\nRestart=always\n[Install]\nWantedBy=multi-user.target\n' \
    "$site" > /etc/systemd/system/lab-site.service
  systemctl daemon-reload
  systemctl enable -q lab-site
  systemctl restart lab-site
  for name in primary spare; do
    minisign -G -W -p "$site/$name.pub" -s "$site/$name.key" >/dev/null
  done
  (cd "$repo/deploy/release" && python3 - "$site") <<'PY'
import sys
from pathlib import Path
import maintain
site = Path(sys.argv[1])
keys = {n: maintain.public_key(site / f"{n}.pub") for n in ("primary", "spare")}
(site / "keys-1.json").write_bytes(maintain.make_keys(1, keys))
PY
  release 0.8.0
  release 0.9.0
  release 0.9.1
  release 0.9.2 broken
  release 0.9.3
  docker images --format '{{.Repository}}:{{.Tag}}' | grep -E "^$hub-.*:0\.9\.[0-3]$" | xargs docker rmi >/dev/null

  # A device without a checkout: only the deploy files of 0.8.0.
  tar xzf "$site/v0.8.0/deploy.tar.gz" -C "$home"
  cd "$home"
  sed "s|^RPBX_DATA_DIR=.*|RPBX_DATA_DIR=$data|; s|^RPBX_LAN_CIDR=.*|RPBX_LAN_CIDR=10.77.0.0/24|" .env.example > .env
  ./deploy/gen-secrets.sh >/dev/null
  ./deploy/prepare-host.sh >/dev/null
  docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d --quiet-pull 2>&1 | tail -1
  ./deploy/hostd/install.sh >/dev/null
  python3 - <<'PY'
import json
from pathlib import Path
p = Path("/etc/rpbx/update.json")
c = json.loads(p.read_text())
c["source"] = {"latest": "http://127.0.0.1:8099/latest",
               "files": "http://127.0.0.1:8099/v{version}/{name}",
               "keys": "http://127.0.0.1:8099/{name}"}
p.write_text(json.dumps(c))
PY
  docker run -d --name rpbx_trunksim --restart always --network host -v "$repo/tests/trunksim:/etc/asterisk:ro" \
    --entrypoint sh rpbx/asterisk:24.0.0 -c 'd="/var/lib/asterisk/db /var/log/asterisk /var/spool/asterisk /var/run/asterisk /var/cache/asterisk"
      mkdir -p $d && chown -R asterisk:asterisk $d && exec asterisk -f' >/dev/null
  docker exec rpbx_api rpbx-admin create-user admin --role admin >/dev/null
  docker exec rpbx_api rpbx-admin create-extension 1001 --name Lab >/dev/null
  echo SimTrunk-Pass-123 | docker exec -i rpbx_api rpbx-admin create-trunk sim --type registration \
    --host 127.0.0.1 --port 5090 --username 9000 --password-stdin >/dev/null
  for _ in $(seq 30); do
    [[ "$(docker exec rpbx_api rpbx-admin health </dev/null)" != *'"registered": ["'* ]] || break
    sleep 1
  done
}

result() {
  python3 - "$data" "$home" <<'PY'
import json, pathlib, subprocess, sys
def run(*a):
    return subprocess.run(a, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()
data, home = map(pathlib.Path, sys.argv[1:])
status = json.loads((data / "hostd/update-status.json").read_text()) if (data / "hostd/update-status.json").exists() else {}
sql = ("docker", "exec", "rpbx_db", "psql", "-U", "rpbx", "-p", "5482", "-qAt", "-c")
health = json.loads(run("docker", "exec", "rpbx_api", "rpbx-admin", "health") or "{}")
print(json.dumps({
    "state": status.get("state"), "error": status.get("error"), "installed": status.get("installed"),
    "health": health,
    "schema": run(*sql, "SELECT version_num FROM alembic_version"),
    "rows": {t: run(*sql, f"SELECT count(*), md5(string_agg({c}, ',' ORDER BY {c})) FROM {t}")
             for t, c in (("extensions", "number || display_name || secret_enc"), ("trunks", "name || host || coalesce(secret_enc, '')"), ("users", "username || password_hash"))},
    "databases": run(*sql, "SELECT datname FROM pg_database WHERE datname LIKE 'rpbx%'").split(),
    "containers": run("docker", "ps", "--filter", "name=rpbx_", "--format", "{{.Image}} {{.Status}}").count("(healthy)"),
    "left": sorted(p.name for p in pathlib.Path("/var/lib/rpbx-update").iterdir() if p.name != ".lock") + sorted(p.name for p in home.iterdir() if p.name not in (".env", ".env.example", "deploy")),
}))
PY
}

cut() {  # the kernel resets the machine at once, without writing anything out
  echo "{\"action\": \"install\", \"version\": \"$2\", \"user\": \"lab\"}" > "$data/hostd/.wish"
  mv "$data/hostd/.wish" "$data/hostd/update-request.json"
  for _ in $(seq 12000); do
    if grep -q "\"step\": \"$1\"" /var/lib/rpbx-update/job.json 2>/dev/null; then
      sleep "${3:-0}"
      echo 1 > /proc/sys/kernel/sysrq
      echo b > /proc/sysrq-trigger
    fi
    sleep 0.05
  done
  echo "the step $1 did not come" >&2
  exit 1
}

case "${1:-}" in
  prepare) prepare; result ;;
  update) python3 -I /usr/local/lib/rpbx/rpbx_update.py install "$2" || true; result ;;
  cut) cut "${@:2}" ;;
  result) result ;;
  *) sed -n '2,15p' "$0"; exit 2 ;;
esac
