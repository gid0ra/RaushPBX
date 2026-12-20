# CLAUDE.md — RaushPBX

RaushPBX is an open-source PBX built on **Asterisk 24 LTS** (license: GPLv3).

## Fixed rules

- **Source of truth:** this folder (`PBX-VOIP`) on the laptop is the main repository.
  Push **only from the laptop**. The server **only pulls** — never commit or push from the server.
- **GitHub:** private repo `gid0ra/RaushPBX`, default branch `main`.
- **Dev server:** `raush-dev` (SSH alias, LAN IP `172.30.20.205`). The same host also runs
  Raush Desk, Raush Verity and AI services. **Never touch any container, network or volume
  whose name does not start with `rpbx`** (compose project name: `rpbx`).
- **Server paths:** code in `/home/claude/projects/raush-pbx`, data in `/mnt/ai-data/raush-pbx`.
- **Secrets:** only in `.env` (git-ignored). Never in Git, never in docs, never in commit messages.
  `.env.example` holds the keys with empty values.
- **Approval:** state the plan and wait for the owner's explicit approval before any change on
  the server or on GitHub (repo settings, push). Read-only checks are fine.
- **Language:** code, comments and base docs in English; every doc has a Persian translation
  (`README.md` + `README.fa.md`, `docs/*.md` + `docs/*.fa.md`).
- **i18n:** every user-facing UI string uses a translation key from day one. No hard-coded UI text.
  Languages now: `en`, `fa` (RTL). More languages later — keep keys language-neutral.
- **Line endings:** LF everywhere (`.gitattributes`); scripts must run on Linux.

## Folder layout

| Path | Purpose |
|---|---|
| `backend/` | API service (management, provisioning) |
| `frontend/` | Web UI; translations in `frontend/locales/{en,fa}.json` |
| `asterisk/` | Dockerfile, entrypoint, config templates (`asterisk/config/`) |
| `templates/trunks/` | SIP trunk templates per provider |
| `deploy/` | `docker-compose.yml`, `gen-secrets.sh`, firewall (`deploy/firewall/`) |
| `docs/` | Documentation (en + fa) |
| `tests/` | Tests |

## Runtime (Phase 0)

- Asterisk 24.0.0 built from source (tarball pinned by SHA-256) — `asterisk/Dockerfile`.
- Compose project `rpbx`, container `rpbx_asterisk`, `network_mode: host`.
- SIP: PJSIP UDP `5060`. RTP: `10000-10999`. Both reachable from the LAN (`172.30.20.0/24`) only:
  PJSIP ACL in config + nftables table `inet rpbx` on the server.
- Config files with secrets (`pjsip.conf`) are rendered from templates at container start
  (`envsubst` with an explicit variable list, so dialplan `${...}` stays intact).
- Persistent data under `/mnt/ai-data/raush-pbx/asterisk/{log,spool,db}`.

## Open items

- **Firewall (from Phase 0):** the LAN-only rules for SIP/RTP (`deploy/firewall/`) are written but
  **not installed**. `ufw` on raush-dev is inactive and must stay off until the owner decides.
  Before any firewall change: show `ufw status verbose`, confirm SSH (22) stays open from
  `172.30.20.0/24`, and afterwards confirm Raush Desk / Raush Verity are still reachable via SSH tunnel.

## Common commands (server)

```bash
cd /home/claude/projects/raush-pbx
git pull --ff-only
docker compose -f deploy/docker-compose.yml --env-file .env up -d --build
docker logs -f rpbx_asterisk
docker exec -it rpbx_asterisk asterisk -rvvv
```
