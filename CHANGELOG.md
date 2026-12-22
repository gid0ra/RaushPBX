# Changelog

**English** · [فارسی](CHANGELOG.fa.md)

## v0.1.0 — 2026-12-22

First usable version ("v0.1 Core").

### Added
- Asterisk 24.0.0 LTS built from source (tarball pinned by SHA-256), PJSIP UDP 5060, RTP 10000–10999, SIP ACL for the LAN
- API (FastAPI, PostgreSQL, Redis): panel users with roles admin and operator, login with rate limiting, sessions, audit log
- Extensions 1000–1999 with encrypted SIP passwords: create, edit, delete, reveal (audited), regenerate; CSV import with dry run and CSV export
- Asterisk configuration generated from the database and applied without restart through ARI, with verification and rollback
- Status API: Asterisk version and uptime, per-extension registration (address, phone/app, latency) through AMI
- Web panel (React): sign-in, dashboard, extensions page with CSV wizard, system page; English and Persian with right-to-left layout; light and dark theme
- `rpbx-admin` command-line tool for users and extensions
- CI: lint, unit and integration tests, Asterisk smoke test, image builds

### Not yet
- Host firewall rules exist in `deploy/firewall/` but are not installed by default
- Trunks, queues, IVR and call records are planned for later versions
