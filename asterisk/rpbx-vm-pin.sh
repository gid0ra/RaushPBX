#!/bin/sh
# RaushPBX — voicemail PIN changed on a phone (voicemail.conf externpasscheck / externpass).
#   rpbx-vm-pin check <mailbox> <context> <old PIN> <new PIN>  -> prints VALID or INVALID
#   rpbx-vm-pin set <context> <mailbox> <new PIN>              -> hands the PIN to the API
# The API reads vmpin-<mailbox>.txt from the recordings directory within seconds, stores the PIN
# encrypted and deletes the file. Only digits reach this script (Asterisk reads DTMF), but every
# argument is checked anyway because Asterisk runs it through /bin/sh.
set -eu

digits() { case "$1" in '' | *[!0-9]*) return 1 ;; *) return 0 ;; esac; }
pin_ok() { digits "$1" && [ "${#1}" -ge 4 ] && [ "${#1}" -le 8 ]; }
# Easy to guess (same rule as the API): the mailbox number, one digit repeated, a run up or down.
trivial() {
  [ "$1" = "$2" ] && return 0
  printf '%s\n' "$1" | awk '{
    for (i = 2; i <= length($0); i++) {
      d = substr($0, i, 1) - substr($0, i - 1, 1)
      if (i == 2) s = d; else if (d != s) exit 1
    }
    exit (s == -1 || s == 0 || s == 1) ? 0 : 1
  }'
}

case "${1:-}" in
check)
  [ "$#" -eq 5 ] && digits "$2" && [ "$3" = rpbx ] && pin_ok "$5" && [ "$5" != "$4" ] \
    && ! trivial "$5" "$2" && echo VALID || echo INVALID
  ;;
set)
  [ "$#" -eq 4 ] && [ "$2" = rpbx ] && digits "$3" && pin_ok "$4" || exit 1
  dir=/var/lib/rpbx/recordings
  umask 007
  tmp="$dir/.vmpin-$3.$$"
  printf '%s\n' "$4" > "$tmp"
  mv -f "$tmp" "$dir/vmpin-$3.txt"
  ;;
*)
  exit 1
  ;;
esac
