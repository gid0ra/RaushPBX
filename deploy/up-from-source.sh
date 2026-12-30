#!/usr/bin/env bash
# Builds the images from this checkout and brings the stack up to date, without a surprise for
# people on the phone: if Asterisk itself has to be replaced (its image or its settings changed),
# nothing is installed and the script says so (exit code 3).
#
#   deploy/up-from-source.sh                      API, panel and the rest; stops before Asterisk
#   deploy/up-from-source.sh --restart-asterisk   also replaces Asterisk, only without active calls
#
# All or nothing on purpose: a new API may write a dialplan that needs the new Asterisk image.
set -euo pipefail

RESTART=no
case "${1:-}" in
  "") ;;
  --restart-asterisk) RESTART=yes ;;
  *) echo "usage: $0 [--restart-asterisk]" >&2; exit 2 ;;
esac

cd "$(dirname "$0")/.."
compose() {
  docker compose -p rpbx -f deploy/docker-compose.yml -f deploy/docker-compose.build.yml \
    --env-file .env "$@"
}

# The panel links to the source of what is installed (AGPL). Set RPBX_SOURCE_URL for a fork.
if [ -z "${RPBX_SOURCE_URL:-}" ] && commit="$(git rev-parse HEAD 2>/dev/null)"; then
  export RPBX_SOURCE_URL="https://github.com/gid0ra/RaushPBX/tree/$commit"
fi

compose build

if [ "$(docker inspect rpbx_asterisk --format '{{.State.Running}}' 2>/dev/null || true)" = true ]; then
  plan="$(compose up -d --no-build --dry-run 2>&1)" || { echo "$plan" >&2; exit 1; }
  steps="$(grep -E '(^|[[:space:]])rpbx_asterisk([[:space:]]|$)' <<<"$plan" || true)"
  # Only "Running" means that Compose leaves the container alone.
  if ! grep -q 'Running' <<<"$steps" || grep -qE 'Recreate|Stopp|Creat|Start|Remov' <<<"$steps"; then
    if [ "$RESTART" != yes ]; then
      echo "Asterisk has to be replaced for this version; that cuts active calls." >&2
      echo "Nothing was installed. To install it: $0 --restart-asterisk" >&2
      exit 3
    fi
    channels="$(docker exec rpbx_asterisk asterisk -rx 'core show channels count')" || channels=
    if ! grep -q '^0 active channels' <<<"$channels"; then
      echo "There are active calls (or Asterisk does not answer). Nothing was installed." >&2
      echo "$channels" >&2
      exit 4
    fi
  fi
fi

compose up -d --no-build
