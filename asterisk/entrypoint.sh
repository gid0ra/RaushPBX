#!/bin/sh
# RaushPBX entrypoint: render config templates from environment, fix ownership, start Asterisk.
set -eu

: "${RPBX_LAN_CIDR:?RPBX_LAN_CIDR is required}"
: "${RPBX_EXT_1001_PASSWORD:?RPBX_EXT_1001_PASSWORD is required}"
: "${RPBX_EXT_1002_PASSWORD:?RPBX_EXT_1002_PASSWORD is required}"

SRC=/usr/share/rpbx/config
DST=/etc/asterisk
# Only these variables are substituted; dialplan variables like ${EXTEN} are left untouched.
VARS='$RPBX_LAN_CIDR $RPBX_EXT_1001_PASSWORD $RPBX_EXT_1002_PASSWORD'

mkdir -p "$DST"
for f in "$SRC"/*.conf; do
  cp "$f" "$DST/$(basename "$f")"
done
for t in "$SRC"/*.conf.tmpl; do
  [ -e "$t" ] || continue
  out="$DST/$(basename "$t" .tmpl)"
  envsubst "$VARS" < "$t" > "$out"
done

mkdir -p /var/lib/asterisk/db /var/log/asterisk /var/spool/asterisk /var/run/asterisk /var/cache/asterisk
chown -R asterisk:asterisk /etc/asterisk /var/lib/asterisk/db /var/log/asterisk \
  /var/spool/asterisk /var/run/asterisk /var/cache/asterisk
chmod 0640 "$DST"/pjsip.conf

exec "$@"
