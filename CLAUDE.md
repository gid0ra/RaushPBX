# CLAUDE.md — RaushPBX

RaushPBX is an open-source PBX built on **Asterisk 24 LTS** (license: AGPL-3.0-or-later;
releases before v0.9.0: GPLv3).

Rules for one particular machine or server (dev server, its paths, approvals, deployment) belong in
`CLAUDE.local.md`, which is git-ignored. Read it too when it exists.

## Project rules

- **GitHub:** `gid0ra/RaushPBX`, default branch `main`. `main` changes only through pull requests
  with green CI.
- **Containers:** Compose project `rpbx`; every container, network and volume name starts with `rpbx`.
  The host may run other services: never touch anything else.
- **Secrets:** only in `.env` (git-ignored). Never in Git, never in docs, never in commit messages.
  `.env.example` holds the keys with empty values (or harmless defaults).
- **Language:** code, comments and base docs in English; every doc has a Persian translation
  (`README.md` + `README.fa.md`, `docs/*.md` + `docs/*.fa.md`).
- **i18n:** every user-facing UI string uses a translation key from day one. No hard-coded UI text.
  Languages now: `en`, `fa` (RTL). More languages later — keep keys language-neutral.
- **Line endings:** LF everywhere (`.gitattributes`); scripts must run on Linux.
- **Workflow:** one branch per issue (`feat/<n>-<slug>`), tests, then a PR with `Closes #n`.

## Folder layout

| Path | Purpose |
|---|---|
| `backend/` | API service (management, provisioning) |
| `frontend/` | Web UI; translations in `frontend/locales/{en,fa}.json` |
| `asterisk/` | Dockerfile, entrypoint, config templates (`asterisk/config/`) |
| `templates/trunks/` | SIP trunk templates per provider |
| `deploy/` | `docker-compose.yml` (released images), `docker-compose.build.yml` (build from source, with `up-from-source.sh`), `gen-secrets.sh`, `prepare-host.sh`, firewall (`deploy/firewall/`), release signing (`deploy/release/`), host service (`deploy/hostd/`) |
| `docs/` | Documentation (en + fa): `admin-guide`, `architecture`; `CHANGELOG.md` at the root |
| `tests/` | Tests |

## Runtime

- Asterisk 24.0.0 built from source (tarball pinned by SHA-256) — `asterisk/Dockerfile`.
- Compose project `rpbx`, container `rpbx_asterisk`, `network_mode: host`.
- SIP: PJSIP UDP `5060`. RTP: `10000-10999`. PJSIP ACL accepts SIP only from the phone
  networks (panel; `RPBX_LAN_CIDR` until saved, `rpbx.networks`) and the trunk providers. The host firewall (`deploy/firewall/`) is on in
  new installations (`prepare-host.sh`, asks for a confirmation); an update never turns it on. A change of
  it needs `tests/firewall/scan.sh` in the test lab.
- Config files with secrets (`pjsip.conf`, `ari.conf`, `manager.conf`) are rendered from templates at
  container start (`envsubst` with an explicit variable list, so dialplan `${...}` stays intact).
- Persistent data under `RPBX_DATA_DIR/asterisk/{log,spool,db,sounds,recordings}`.
- Configuration from the database is written by `rpbx_api` to `RPBX_DATA_DIR/asterisk/generated`
  (`pjsip_rpbx.conf`, `extensions_rpbx.conf`, `queues_rpbx.conf`, `voicemail_rpbx.conf`,
  `say_rpbx.conf`, `musiconhold_rpbx.conf`, plus `.bak`), mounted read-only into
  Asterisk at `/etc/asterisk/rpbx` and loaded via `#tryinclude`. After each change the API reloads
  `app_playback.so`, `app_voicemail.so`, `res_musiconhold.so`, `res_pjsip.so`, `res_pjsip_outbound_registration.so`, `app_queue.so` and
  `pbx_config.so` through ARI,
  checks the endpoints and rolls back on error.
  Never edit the generated files by hand. Manual re-apply: `POST /api/asterisk/apply` (admin).
- Voicemail: mailboxes `<n>@rpbx` in `RPBX_DATA_DIR/asterisk/spool/voicemail`, mounted read-write into
  `rpbx_api` (group 2000, Asterisk umask 007). Heard/delete go through AMI (write class `user`).
  `*97` opens only the calling phone's own mailbox.
- Voices of the system prompts (`rpbx.voices`): packages in `backend/voices` (description in Git, audio never:
  `backend/voices/README.md`); the language code of a call is the folder `rpbx/voices/<lang>_<code>`.
- Ready-made hold music (`rpbx.ready_music`): description in `backend/music`, audio never in Git.
- Ports (all on `127.0.0.1`): web 8480, API 8481, ARI 8482, AMI 8483 (status: contacts,
  registrations, queues; voicemail move/remove), PostgreSQL 5482, Redis 6382.
- Panel on the LAN only with `RPBX_PANEL_HTTPS=on`: 443 and 80 (redirect) in `rpbx_web`; certificate and
  CA in `RPBX_DATA_DIR/tls` made by `rpbx_api` (`rpbx.tls`); management networks only.
- Host service `rpbx-hostd` (optional, systemd, `deploy/hostd`): fixed commands over a Unix socket in
  `RPBX_DATA_DIR/hostd`; the only way from `rpbx_api` to the host. Never mount the Docker socket.
- Updater `rpbx-update` (`deploy/update`, systemd, root): signed releases only, state in
  `/var/lib/rpbx-update`; every step can be repeated after a power cut. A change of it needs
  `tests/repo/test_update.py` and `tests/update/device.sh` in the test lab.
- Backups (`rpbx.backup`, `rpbx-admin backup|restore`): age-encrypted tar in `RPBX_DATA_DIR/backups`.
  Columns (and keys in `app_settings` values) that end in `_enc` are encrypted again on restore: name new
  secrets like that. Copies to SFTP/SMB run in a process of their own (`rpbx.backup_copy`).
- Phone provisioning: `rpbx_prov` (same image, `rpbx-prov`) serves plain HTTP on the PBX's LAN
  address only (`RPBX_PBX_ADDRESS` or found in the phone networks), port 8485: `/p/<token>/<file>`,
  one random token per phone, only to the phone networks, every fetch audited. Templates in
  `backend/src/rpbx/phone_templates/`. Cisco 79xx: TFTP on UDP 69 in `rpbx_prov` (starts as root
  to bind, then runs as `rpbx`); a phone's own file only while an admin has opened it (15 minutes
  or until its extensions have registered); firmware from `RPBX_DATA_DIR/tftp`.

## Product decisions

- Public, free and open-source software, not only for one company. All features are free now;
  some add-ons or services may be paid later.
- No company name, number, network or working method in code, texts or defaults.
- Country, language, time zone, calendar, week start, currency, tax and phone number format are
  settings. Iran and Persian are one complete choice, not the only mode.
- CRM, call center and survey are modules, switched on and off in settings; off never deletes data.
- A new installation must make sense to someone who does not know VoIP. Secure defaults.
- No data leaves the user's server without their clear permission.
- Merge no outside code until the owner has decided about a CLA.
- Roles: `admin` = everything; `operator` = **read-only** (no secrets); others are made in the panel. Every
  route asks for a permission (`rpbx.permissions`), never for a role; secrets have permissions of their own.
- SIP passwords: stored **encrypted** (key `RPBX_SECRET_KEY` in `.env`); admin may reveal them,
  every reveal is written to the audit log.
- Number ranges: extensions **1000–1999**, voice menus 2000–2099, ring groups 2100–2199,
  call queues 2200–2299.
