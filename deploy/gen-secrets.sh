#!/usr/bin/env bash
# Create .env from .env.example (if missing) and fill empty password fields with strong random values.
# Existing values are never overwritten.
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || cp .env.example .env
chmod 600 .env

gen() { openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 24; }

for key in RPBX_EXT_1001_PASSWORD RPBX_EXT_1002_PASSWORD; do
  if grep -qE "^${key}=$" .env; then
    sed -i "s|^${key}=$|${key}=$(gen)|" .env
    echo "generated ${key}"
  else
    echo "kept ${key}"
  fi
done
