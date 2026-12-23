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
| `docs/` | Documentation (en + fa): `admin-guide`, `architecture`; `CHANGELOG.md` at the root |
| `tests/` | Tests |

## Runtime (Phase 0)

- Asterisk 24.0.0 built from source (tarball pinned by SHA-256) — `asterisk/Dockerfile`.
- Compose project `rpbx`, container `rpbx_asterisk`, `network_mode: host`.
- SIP: PJSIP UDP `5060`. RTP: `10000-10999`. PJSIP ACL accepts SIP only from `172.30.20.0/24`.
  The host firewall (`deploy/firewall/`) is **not installed** yet — see Open items.
- Config files with secrets (`pjsip.conf`) are rendered from templates at container start
  (`envsubst` with an explicit variable list, so dialplan `${...}` stays intact).
- Persistent data under `/mnt/ai-data/raush-pbx/asterisk/{log,spool,db}`.
- Extensions from the database are written by `rpbx_api` to `/mnt/ai-data/raush-pbx/asterisk/generated`
  (`pjsip_rpbx.conf`, `extensions_rpbx.conf`, `queues_rpbx.conf`, plus `.bak`), mounted read-only into
  Asterisk at `/etc/asterisk/rpbx` and loaded via `#tryinclude`. After each change the API reloads
  `res_pjsip.so`, `res_pjsip_outbound_registration.so`, `app_queue.so` and `pbx_config.so` through ARI
  (`127.0.0.1:8482`), checks the endpoints and rolls back on error.
  Never edit the generated files by hand. Manual re-apply: `POST /api/asterisk/apply` (admin).

## Phase 1 decisions (owner, 2026-12-20)

- Milestone `v0.1 Core`, issues #1–#15, done **in order**. One branch per issue (`feat/<n>-<slug>`),
  tests, then a PR with `Closes #n`, assigned to `gid0ra`. Since 2026-12-22 (owner's decision) Claude
  merges its own PR once CI is green; if GitHub blocks a merge, leave it for the owner.
- **At most one PR waiting for merge.** If the previous PR is not merged, wait and remind the owner.
- After each merge: auto-deploy on raush-dev (`git pull` + `docker compose -p rpbx up -d --build`),
  touching only `rpbx_*` containers. Then tell the owner step by step what to test and how to merge.
- Roles: `admin` = everything; `operator` = **read-only** (dashboard + extension list, no secrets).
- SIP passwords: stored **encrypted** (key `RPBX_SECRET_KEY` in `.env`); admin may reveal them,
  every reveal is written to the audit log (needed for phone provisioning in Phase 2).
- Extension range: **1000–1999**. Later phases: voice menus 2000–2099, ring groups 2100–2199,
  call queues 2200–2299.
- Ports (all `127.0.0.1` on raush-dev): web 8480, API 8481, ARI 8482, AMI 8483 (status: contacts, registrations, queues),
  PostgreSQL 5482, Redis 6382.
- Out of scope for Phase 1: trunks, queues, IVR, CDR.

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
