# RaushPBX architecture

**English** · [فارسی](architecture.fa.md)

State of version **v0.3.0**.

## Containers

All containers belong to the Compose project `rpbx` and use host networking. Everything except SIP and RTP listens on `127.0.0.1`.

```text
 phones (LAN) ── SIP 5060/udp, RTP 10000-10999/udp ──► rpbx_asterisk
                                                          ▲   ▲
 browser ── SSH tunnel ──► rpbx_web (nginx, 127.0.0.1:8480)    │   │ ARI 8482 (reload, info)
                             │ /api                       │   │ AMI 8483 (contacts)
                             ▼                            │   │
                           rpbx_api (FastAPI, 127.0.0.1:8481) ┘
                             │            │       writes generated config ──► /etc/asterisk/rpbx (read-only in Asterisk)
                             ▼            ▼
                 rpbx_db (PostgreSQL, 5482)  rpbx_redis (6382)
                             ▲
 rpbx_asterisk ── call records (cdr_pgsql, role rpbx_cdr: insert only) ┘
```

| Container | Role |
|---|---|
| `rpbx_asterisk` | Asterisk 24.0.0 built from source. PJSIP on UDP 5060, RTP 10000–10999, ACL limited to `RPBX_LAN_CIDR` and the trunk providers. Writes call records to `rpbx_db`. ARI on 8482 and AMI on 8483, both loopback only |
| `rpbx_api` | REST API under `/api` (OpenAPI at `/api/docs`). Users, sessions, extensions, CSV, Asterisk configuration, status. `rpbx-admin` CLI |
| `rpbx_db` | PostgreSQL: users, extensions (SIP passwords encrypted), trunks (passwords encrypted), routes, call settings, call records, audit log. A password is required for every TCP connection, also from loopback (`deploy/postgres/pg_hba.conf`) |
| `rpbx_redis` | Sessions, login rate limits, locks, short status cache |
| `rpbx_web` | Unprivileged nginx serving the React panel, proxying `/api` to `rpbx_api`; strict CSP and security headers |

## Configuration of Asterisk

- Static files in `asterisk/config/` are part of the image. Files with secrets (`pjsip.conf`, `ari.conf`, `manager.conf`) are rendered from `*.tmpl` at container start with `envsubst` and an explicit variable list, so dialplan `${...}` stays untouched.
- Extensions, trunks, routes and call settings live in the database. On every change `rpbx_api`:
  1. renders `pjsip_rpbx.conf` and `extensions_rpbx.conf` from Jinja2 templates (all values validated again),
  2. writes them atomically to the generated directory (mode 0640, previous version kept as `.bak`, an `.unverified` marker until verified),
  3. reloads `res_pjsip.so`, `res_pjsip_outbound_registration.so` and `pbx_config.so` through ARI,
  4. checks every endpoint (extensions and `trunk-<id>`) through ARI and restores the previous files if Asterisk disagrees.
- Changes are debounced (2 s); a Redis lock prevents two applies at the same time; failed background applies are retried with backoff. The API also applies once at start.
- The generated directory is owned by `2001:2000` with mode `2750`: the API (uid 2001) writes, Asterisk (gid 2000) reads, nobody else.

## Calls

```text
 phone ──► [internal] ──► extension? ──► ring it
                │
                └──► [rpbx-outbound]: first route whose pattern matches
                        ├─ number cleaned to digits * # +, checked for length (fails closed)
                        ├─ category (emergency, local, mobile, national, international) vs. the extension's permission
                        ├─ limits: per trunk and in total, counted on the trunk call (emergency is exempt)
                        └─ Dial trunk 1 ─(down / refused / full)─► trunk 2 ─► …

 provider ──► [from-trunk] (only trunk endpoints, matched by provider address)
                └──► number called (request URI, or To header) ──► [rpbx-inbound] route ──► extension
                                                                       └── no route ──► default (1001) or refuse
```

- Trunks: a registration trunk has an outbound registration whose auth section name includes a hash of the credentials, so a changed password re-registers on reload. The provider's IPv4 address (resolved for host names) is added to the SIP ACL.
- Phones transfer into `[rpbx-transfer]`, which only has extensions, so a transfer cannot reach an outside number around the permission.
- Trunk status comes from AMI: `PJSIPShowRegistrationsOutbound` for registration trunks, the qualify result for IP trunks.
- `tests/trunksim` is a second, small Asterisk used as a test provider by the smoke test and on the dev server (Compose profile `test`).

## Call records

- Asterisk's `cdr_pgsql` writes one record per party pair into the table `cdr`, as the role `rpbx_cdr`, which may only insert. Unanswered, busy, failed and refused calls are recorded too. Times are UTC.
- The dialplan adds `rpbx_direction`, `rpbx_from`, `rpbx_to`, `rpbx_extension`, `rpbx_trunk`, and `rpbx_result` for calls RaushPBX refused itself (denied, limit, no-route, invalid, failed).
- A call can have several records: one per trunk tried, or after a transfer. They share `linkedid`. The API shows one row per call: its answered record with the longest talk time, else the latest one.
- `rpbx_api` sets the password of `rpbx_cdr` at start from `RPBX_CDR_DB_PASSWORD`. It sends a SCRAM verifier, never the password. It then unloads and loads `cdr_pgsql` through ARI, because the module reads the table's columns only when it connects at load time.
- The API deletes records older than the retention setting (`cdr.retention_days`, default 365) shortly after start, then daily.

## NAT

The public address set in the panel is appended to the UDP transport as `external_media_address` and `external_signaling_address`. `local_net` is the LAN and loopback. The transport has `allow_reload = yes`, so a reload of `res_pjsip` applies it without a restart.

## Security

- Panel passwords are hashed; sessions are random tokens in Redis, sent as an `HttpOnly`, `SameSite=Strict` cookie. Login attempts are limited per user and per address.
- Roles: `admin` may do everything; `operator` is read-only and never sees SIP passwords. Checked by the API on every request; the panel only hides what the role cannot use.
- SIP passwords are encrypted with Fernet using `RPBX_SECRET_KEY`. Reveal, regenerate, export with passwords, logins and changes are written to the audit log.
- Every secret is in `.env` (git-ignored, mode 600), generated by `deploy/gen-secrets.sh`.
- PostgreSQL asks every TCP connection for a password, also from programs on the server itself: with host networking, loopback is shared with everything on the server. Asterisk's database role can only add call records.

## Frontend

React, Vite, TypeScript, Tailwind CSS, TanStack Query, React Router, i18next. Translations are in `frontend/locales/{en,fa}.json` with language-neutral keys; Persian switches the page to right-to-left. An ESLint rule rejects UI text without a translation key, and a test checks that both languages have the same keys.

## Tests and CI

GitHub Actions on every pull request: shell and Compose checks, translation key parity, Ruff and pytest with real PostgreSQL and Redis, an Asterisk build with a smoke test (boot, dialplan, ARI and AMI on loopback, config reload), and frontend lint, tests and image build.

## Not in v0.3.0

Queues, IVR, call recording, phone provisioning. The host firewall rules in `deploy/firewall/` are ready but not installed by default. They allow the LAN and the trunk providers, and the providers' addresses are refreshed every 5 minutes.
