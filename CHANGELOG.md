# Changelog

**English** · [فارسی](CHANGELOG.fa.md)

## v0.3.0 — 2026-12-22

NAT and call records ("v0.3 NAT and call records").

### Added
- Public address for a server behind a router (System page → Network (NAT)), with a Detect button (STUN); applied by a reload, no Asterisk restart
- Router guide in the admin guide: port forwarding, SIP ALG, checks
- Call records: Asterisk writes every call to PostgreSQL with an insert-only role, including unanswered, busy, failed and refused calls. Each record has direction, numbers, extension, trunk and result.
- Panel page Call records: filters, one row per call, CSV download in your time zone. "Calls today" on the dashboard. Retention setting (default 365 days) with automatic daily cleanup.
- API: `/api/cdr` (filters, paging), `/api/cdr/summary`, `/api/cdr/export.csv`, `/api/settings/call-records`, `/api/settings/network`
- Host firewall rules also allow the trunk providers (refreshed every 5 minutes, `rpbx-admin firewall-sources`), with an option to accept voice from anywhere. They are still not installed by default.

### Security
- PostgreSQL trusted every loopback connection without a password (the image default). With host networking, that meant every program on the server. A password is now required for all TCP connections (`deploy/postgres/pg_hba.conf`).

### Upgrade
- Run `deploy/gen-secrets.sh`: it adds `RPBX_CDR_DB_PASSWORD`. Backups with `pg_dump` now use the socket (see the admin guide).

### Not yet
- Queues, IVR, call recording, phone provisioning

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
