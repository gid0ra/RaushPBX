# RaushPBX

**English** · [فارسی](README.fa.md)

RaushPBX is an open-source IP-PBX built on **Asterisk 24 LTS**, packaged with Docker.

> Status: **Phase 0 — core**. Asterisk 24 built from source, two test extensions, internal calls and an echo test.

## Features (Phase 0)

- Asterisk 24.0.0 LTS built from source in a Docker image
- PJSIP over UDP 5060, RTP on 10000–10999
- Extensions (1000–1999) managed through the API, stored with encrypted SIP passwords, applied to Asterisk without restart
- Echo test on `600`
- All secrets in `.env` (never committed)

## Layout

| Path | Purpose |
|---|---|
| `backend/` | API service (planned) |
| `frontend/` | Web UI (React, i18n en/fa with RTL, light/dark theme) |
| `asterisk/` | Dockerfile and Asterisk configuration templates |
| `templates/trunks/` | SIP trunk provider templates |
| `deploy/` | Docker Compose, firewall and deployment scripts |
| `docs/` | Documentation |
| `tests/` | Tests |

## Quick start

```bash
cp .env.example .env
./deploy/gen-secrets.sh        # fills random passwords into .env
sudo deploy/prepare-host.sh    # data directories
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
docker exec rpbx_api rpbx-admin create-user admin --role admin          # prints the password
docker exec rpbx_api rpbx-admin create-extension 1001 --name "Test 1001" # prints the SIP password
sudo deploy/firewall/install.sh 172.30.20.0/24   # SIP/RTP from LAN only
```

Register a softphone with server IP, port `5060/UDP`, the extension number as username and its SIP password. Dial `600` for the echo test or another extension.

Open the panel through an SSH tunnel: `ssh -L 8480:127.0.0.1:8480 <server>`, then `http://127.0.0.1:8480`.

## Security

SIP and RTP should only be reachable from the LAN. See `deploy/firewall/`.

## Internationalization

Every user-facing string uses a translation key. Current languages: English (`en`) and Persian (`fa`).

## License

GNU General Public License v3.0 — see [LICENSE](LICENSE).
