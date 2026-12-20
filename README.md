# RaushPBX

**English** · [فارسی](README.fa.md)

RaushPBX is an open-source IP-PBX built on **Asterisk 24 LTS**, packaged with Docker.

> Status: **Phase 0 — core**. Asterisk 24 built from source, two test extensions, internal calls and an echo test.

## Features (Phase 0)

- Asterisk 24.0.0 LTS built from source in a Docker image
- PJSIP over UDP 5060, RTP on 10000–10999
- Test extensions `1001` and `1002` with random strong passwords
- Echo test on `600`
- All secrets in `.env` (never committed)

## Layout

| Path | Purpose |
|---|---|
| `backend/` | API service (planned) |
| `frontend/` | Web UI with i18n (en, fa) (planned) |
| `asterisk/` | Dockerfile and Asterisk configuration templates |
| `templates/trunks/` | SIP trunk provider templates |
| `deploy/` | Docker Compose, firewall and deployment scripts |
| `docs/` | Documentation |
| `tests/` | Tests |

## Quick start

```bash
cp .env.example .env
./deploy/gen-secrets.sh        # fills random passwords into .env
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
docker exec -it rpbx_asterisk asterisk -rvvv
sudo deploy/firewall/install.sh 172.30.20.0/24   # SIP/RTP from LAN only
```

Register a softphone with server IP, port `5060/UDP`, username `1001` or `1002`, and the password from `.env`. Dial `600` for the echo test or the other extension.

## Security

SIP and RTP should only be reachable from the LAN. See `deploy/firewall/`.

## Internationalization

Every user-facing string uses a translation key. Current languages: English (`en`) and Persian (`fa`).

## License

GNU General Public License v3.0 — see [LICENSE](LICENSE).
