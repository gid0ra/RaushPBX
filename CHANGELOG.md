# Changelog

**English** · [فارسی](CHANGELOG.fa.md)

## v0.2.0 — 2026-12-22

Telephone providers ("v0.2 Trunks").

### Added
- Trunks: registration (username and password) and IP trunks with encrypted passwords, codecs, caller ID and a concurrent-call limit; live status (registered, rejected, reachable) on the trunks page and the dashboard; provider address added to the SIP access list automatically
- Outbound routes: number patterns with prefix and prepend, ordered trunks with failover when a trunk is down, refuses or is full; caller ID per extension or per trunk
- Inbound routes: number called → extension; other numbers go to a default extension (1001 at first) or are refused; the caller's number is shown on the phone
- Call permission per extension (internal, local, mobile, national, international; default national); emergency numbers 110, 112, 115, 125 always allowed; transfers only reach extensions
- Limits on concurrent outside calls per trunk and in total
- Panel pages: Trunks, Call routes (outbound, inbound, call settings); permission and caller ID in the extension dialog
- Trunk templates in `templates/trunks/`; a test provider (`tests/trunksim`) for the smoke test and the dev server
- Admin guide sections on trunks, routes, permissions and network notes

### Not yet
- A server behind NAT (external address settings); queues, IVR and call records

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
