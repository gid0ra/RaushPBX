<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/raushpbx-mark-dark.svg"><img src="docs/images/raushpbx-mark.svg" alt="RaushPBX" width="112"></picture></p>

# RaushPBX

**English** · [فارسی](README.fa.md)

RaushPBX is an open-source IP-PBX built on **Asterisk 24 LTS**, packaged with Docker, with a web panel in English and Persian.

> Status: **v0.9.0 — new look, reports for managers, live dashboard, everything usable on a phone**. Extensions, telephone providers (trunks), outbound and inbound call routes, call permissions, NAT, call records, sounds, voice menus (IVR), office hours, ring groups and call queues, voicemail, phone provisioning, setup wizard, HTTPS on the LAN, encrypted backups, signed updates with rollback, firewall.

## Features

- Asterisk 24.0.0 LTS built from source in a Docker image
- PJSIP over UDP 5060, RTP on 10000–10999, SIP accepted from the LAN and the trunk providers only; works behind a router (NAT) with the public address set in the panel
- Web panel (English and Persian, right-to-left, light and dark theme):
  - dashboard: Asterisk state, phones online, calls today, call queues with waiting callers and members, registered phones with address and latency, refreshed every 5 s
  - extensions: search, create, edit, delete, show or renew the SIP password, CSV import with a check before saving, CSV export
  - trunks: connect a provider by username and password or by IP, starting from a template; live registration status
  - call routes: outbound routes with number patterns and trunk failover, inbound routes from a number to an extension, a voice menu, a ring group, a queue, a voicemail box or hang up, with office hours; call limits
  - sounds: upload (WAV, MP3, OGG, M4A, FLAC), listen in the browser, or record on a phone with `*77`
  - voice menus (IVR): greeting, keys 0–9 * # to extensions, other menus, hang up or repeat; direct dial; tries and fallback
  - office hours: weekly hours (week starting Saturday), holidays, time zone (default Asia/Tehran)
  - ring groups: several extensions on one number, all together or one after another, with a fallback
  - call queues: callers wait with music on hold; six strategies, longest wait, queue size, rest after a call, position announcement, fallback
  - voicemail per extension: unanswered calls leave a message; listen on the phone with `*97` or in the browser; PIN shown and renewed in the panel; message light on the phone
  - phones: list by MAC address with brand, model and extension, CSV import and export; automatic settings for Yealink, Grandstream and Cisco multiplatform phones over the LAN (port 8485, one random link per phone, every fetch audited); softphone setup for Linphone by QR code (one-time link)
  - call permission per extension (internal, local, mobile, national, international) and outside caller ID; emergency numbers always allowed
  - call records: every call with direction, numbers, voice menus and keys, extension, trunk, result and talk time; filters and CSV export; kept 365 days
  - roles: **admin** (everything), **operator** (read-only), and your own with access per section
- Extension changes reach Asterisk within seconds without a restart; a failed change is rolled back
- SIP passwords stored encrypted; every reveal is written to the audit log
- Echo test on `600`
- All secrets in `.env` (never committed)

## Documentation

| Document | English | فارسی |
|---|---|---|
| Admin guide (install, panel access, extensions, CSV, trunks, call routes and permissions, call records, sounds, voice menus, office hours, troubleshooting) | [docs/admin-guide.md](docs/admin-guide.md) | [docs/admin-guide.fa.md](docs/admin-guide.fa.md) |
| Architecture | [docs/architecture.md](docs/architecture.md) | [docs/architecture.fa.md](docs/architecture.fa.md) |
| Release signing (maintainer) | [docs/release-signing.md](docs/release-signing.md) | [docs/release-signing.fa.md](docs/release-signing.fa.md) |
| Changes | [CHANGELOG.md](CHANGELOG.md) | [CHANGELOG.fa.md](CHANGELOG.fa.md) |

## Quick start

```bash
git checkout "$(git describe --tags --abbrev=0 origin/main)"   # the latest release
cp .env.example .env
./deploy/gen-secrets.sh        # fills random passwords into .env
sudo deploy/prepare-host.sh    # data directories
docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d
docker exec rpbx_api rpbx-admin setup-code   # then open the panel: the setup wizard asks for this code
```

Open the panel through an SSH tunnel: `ssh -L 8480:127.0.0.1:8480 <server>`, then `http://127.0.0.1:8480`. The full walkthrough is in the [admin guide](docs/admin-guide.md).

## Layout

| Path | Purpose |
|---|---|
| `backend/` | API service (FastAPI): users, extensions, Asterisk config, status |
| `frontend/` | Web panel (React, i18n en/fa with RTL, light/dark theme) |
| `asterisk/` | Dockerfile and Asterisk configuration templates |
| `templates/trunks/` | SIP trunk provider templates |
| `deploy/` | Docker Compose, firewall and deployment scripts |
| `docs/` | Documentation |
| `tests/` | Tests |

## Security

The panel, API and Asterisk management ports listen on `127.0.0.1` only. On the LAN the panel is served over HTTPS, only when turned on and only to the management networks. New installations start with a host firewall that closes everything the PBX does not need (`deploy/firewall/`).

To report a vulnerability, see [SECURITY.md](SECURITY.md) (please do not open a public issue).

## License

GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later) — see [LICENSE](LICENSE). Releases before v0.9.0 stay under the GNU General Public License v3.0.

Whoever runs a changed version for others over a network must offer them its source code (section 13). The panel links to the source of the installed version; a build of a changed version sets its own address with `RPBX_SOURCE_URL`.

Libraries, font, sounds and other parts that are not ours: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
