#!/bin/sh
# Runs before nginx starts. Turns HTTPS on once rpbx_api has made the certificate, and loads a
# renewed one. Until then, and when something is wrong, 127.0.0.1:8480 works as always.
set -eu
CERT=/etc/rpbx-tls/panel.pem
CONF=/etc/nginx/conf.d/https.conf
rm -f "$CONF"
[ "${RPBX_PANEL_HTTPS:-off}" = on ] || exit 0

turn_on() {
  cp /etc/nginx/rpbx/https.conf "$CONF"
  if nginx -t -q 2>/tmp/https-error; then return 0; fi
  echo "rpbx: HTTPS stays off: $(cat /tmp/https-error)" >&2
  rm -f "$CONF"
  return 1
}
state() { sha256sum "$CERT" 2>/dev/null || true; }

seen="$(state)"
[ -z "$seen" ] || turn_on || true
(
  while sleep 5; do
    now="$(state)"
    [ -n "$now" ] && [ "$now" != "$seen" ] || continue
    seen="$now"
    if turn_on; then nginx -s reload; echo "rpbx: panel certificate loaded"; fi
  done
) &
