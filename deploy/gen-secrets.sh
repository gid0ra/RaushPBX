#!/usr/bin/env bash
# Create or update .env from .env.example:
#  - keys missing from .env are appended (with the example's default value)
#  - empty *_PASSWORD / *_SECRET* / *_KEY values are filled with strong random values
# Existing values are never overwritten.
set -euo pipefail
cd "$(dirname "$0")/.."

touch .env
chmod 600 .env

gen() { openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 32; }

while IFS= read -r line; do
  [[ "$line" =~ ^([A-Z0-9_]+)=(.*)$ ]] || continue
  key="${BASH_REMATCH[1]}"
  default="${BASH_REMATCH[2]}"
  if ! grep -qE "^${key}=" .env; then
    echo "${key}=${default}" >> .env
    echo "added ${key}"
  fi
  if [[ "$key" =~ (PASSWORD|SECRET|_KEY)$|SECRET ]] && grep -qE "^${key}=$" .env; then
    sed -i "s|^${key}=$|${key}=$(gen)|" .env
    echo "generated ${key}"
  fi
done < .env.example
