# RaushPBX admin guide

**English** · [فارسی](admin-guide.fa.md)

This guide covers version **v0.2.0**: installing RaushPBX, opening the web panel, managing extensions, connecting a telephone provider, call routes and permissions, and fixing common problems.

## 1. What you need

- A Linux server on your LAN with Docker Engine and the Docker Compose plugin, `git` and `openssl`
- About 3 GB of free disk for the images (Asterisk is compiled during the first build, which takes several minutes)
- SSH access to the server
- Free ports on the server: `5060/udp` (SIP), `10000–10999/udp` (voice), and on `127.0.0.1` only: `8480` (panel), `8481` (API), `8482` (ARI), `8483` (AMI), `5482` (PostgreSQL), `6382` (Redis)

All RaushPBX containers, networks and volumes start with `rpbx`, so they can share a server with other services.

## 2. Install

```bash
git clone https://github.com/gid0ra/RaushPBX.git raush-pbx
cd raush-pbx
cp .env.example .env
nano .env                      # check RPBX_DATA_DIR and RPBX_LAN_CIDR (your LAN, e.g. 192.168.1.0/24)
./deploy/gen-secrets.sh        # fills every empty password/key with a random value
sudo deploy/prepare-host.sh    # creates the data directories
docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d --build
docker ps --filter name=rpbx   # all rpbx_* containers should be "Up" (healthy)
```

> **Back up `.env`.** `RPBX_SECRET_KEY` encrypts the SIP passwords in the database. If it is lost, the stored SIP passwords cannot be read any more.

## 3. Create the first admin

```bash
docker exec rpbx_api rpbx-admin create-user admin --role admin
```

The command prints a random password once. Other useful commands:

| Task | Command |
|---|---|
| New random password, printed once (also signs the user out) | `docker exec rpbx_api rpbx-admin set-password admin` |
| Read-only user | `docker exec rpbx_api rpbx-admin create-user ali --role operator` |
| Change role | `docker exec rpbx_api rpbx-admin set-role ali --role admin` |
| Disable / enable | `docker exec rpbx_api rpbx-admin disable ali` / `enable ali` |
| List users | `docker exec rpbx_api rpbx-admin list-users` |

## 4. Open the panel

The panel listens only on the server itself (`127.0.0.1:8480`). From your computer, open an SSH tunnel and keep that window open:

```bash
ssh -L 8480:127.0.0.1:8480 user@server
```

This works the same in Windows PowerShell, macOS and Linux. Then open **http://127.0.0.1:8480** in your browser and sign in.

- Language (English / فارسی) and theme (system / light / dark) are at the top; the browser remembers them.
- After 5 wrong passwords the account is locked for 15 minutes. An admin can unlock it at once with `set-password`.
- A session ends after 8 hours without use, and after 24 hours at most.

### Roles

| | Admin | Operator |
|---|---|---|
| Dashboard, extension list, CSV export without passwords | ✓ | ✓ |
| Create, edit, delete extensions; CSV import | ✓ | |
| Show, copy or renew SIP passwords; export with passwords | ✓ | |
| Trunk and route lists, trunk status, call settings (read-only) | ✓ | ✓ |
| Create, edit, delete trunks and routes; show trunk passwords; change call settings and permissions | ✓ | |
| Call records: list, filters, CSV download | ✓ | ✓ |
| System page (apply configuration, network (NAT), call record retention) | ✓ | |

## 5. Dashboard

Refreshes every 5 seconds and shows:

- **Asterisk**: running or not reachable, version, time since start
- **Phones online**: how many enabled extensions have a registered phone
- **Calls today**: total, answered, outside calls in and out, missed incoming calls
- **Server status**: API, database and Redis
- **Trunks**: the status of each provider connection (see section 8)
- **Registered phones**: number, name, address, phone or app, latency

Extension states: **Online** (registered and answering), **Not responding** (registered but the phone stopped answering, e.g. switched off), **Offline** (not registered), **Disabled**.

## 6. Extensions

Menu **Extensions**. Numbers are **1000–1999**.

- **New extension**: number and name. Leave the password empty to get a strong one. The password is shown once after saving; copy it into the phone.
- **Password**: shows the current SIP password (every view is written to the audit log). **New password** creates a new one; the phone stops working until you enter the new password.
- **Edit**: change the name or turn the extension off. A disabled extension cannot register.
- **Delete**: removes the extension; its phone stops working.

Changes reach Asterisk within a few seconds without dropping calls. If Asterisk rejects a change, the previous configuration is restored.

### Set up a phone or softphone

| Setting | Value |
|---|---|
| Server / domain | server IP on the LAN |
| Port / transport | `5060` / UDP |
| User name and auth user | the extension number, e.g. `1001` |
| Password | the extension's SIP password |

Dial `600` for the echo test (you hear yourself) or another extension number.

## 7. Import from CSV

**Import CSV** opens a wizard. Use **Download a template** for the right format:

```csv
number,display_name,password,enabled
1001,Reception,,true
1002,Sales,,true
```

| Column | Required | Rule |
|---|---|---|
| `number` | yes | digits, inside 1000–1999, not already used, once per file |
| `display_name` | yes | 1–64 characters, without `" < > ; \` |
| `password` | no | empty = generated; otherwise 16–64 characters with letters and digits |
| `enabled` | no | `true` / `false` (also `yes`/`no`, `1`/`0`); empty = true |

The file must be UTF-8, at most 1 MB and 2000 rows. After you choose the file, it is **checked first** and every problem is listed by row. Nothing is saved until the file is clean and you press **Import**. Fix the file and choose it again.

**Export CSV** downloads all extensions. **Export CSV with passwords** (admin) includes the SIP passwords and is written to the audit log; keep that file safe and delete it after use.

## 8. Trunks (outside lines)

A **trunk** connects RaushPBX to a telephone provider. Menu **Trunks** → **New trunk**.

1. **Start from**: *Provider with username and password* (most providers) or *Provider by IP address*. The same templates are in `templates/trunks/`.
2. **ID**: a short name such as `provider1` (lowercase letters, digits, `-`, `_`; cannot be changed later). **Name**: what the panel shows.
3. **Provider address** and **Port**: from your provider, usually port `5060`.
4. For a registration trunk, the **Username** and **Password** from your provider. The password is stored encrypted; **Password** in the list shows it again (written to the audit log).
5. **Codecs**: keep `alaw` and `ulaw` unless the provider asks for something else.
6. **Caller ID** (optional): the number the provider should show for your calls. **Concurrent calls** (optional): the most calls this trunk may carry at once.
7. **Advanced settings**, only when the provider asks for them: a different authentication username, *From user* and *From domain*.

After saving, the list shows the status within a few seconds:

| Status | Meaning |
|---|---|
| Registered | The provider accepted the username and password |
| Rejected by the provider | Wrong username or password, or the account is blocked |
| Not registered | No answer yet, or the provider cannot be reached |
| Reachable / Unreachable | IP trunk: the provider answers (or not) the regular check |

The provider's address is added to the SIP access list automatically, so calls from it are accepted even though it is outside the LAN.

### Network notes

- RaushPBX must reach the provider on its SIP port, and the provider must be able to send audio to the RTP ports `10000–10999/udp` of this server.
- Nothing else is needed when the server has a public IP itself, or the provider is on the same network or over a VPN.
- Behind a home or office router (NAT), follow the next section.
- The optional host firewall in `deploy/firewall/` (section 15) allows the LAN and the trunk providers.

### Behind a router (NAT)

When the server has a private address (for example `172.30.20.205`) and reaches the internet through a router, do both steps:

1. **On the router**, forward these ports to the server's LAN address. The menu is usually called *Port forwarding*, *Virtual server* or *NAT*.

   | Port | Protocol | Purpose |
   |---|---|---|
   | `5060` | UDP | SIP (call setup) |
   | `10000–10999` | UDP | Voice (RTP) |

   If the router has a *SIP ALG* or *SIP helper* option, turn it **off**: it rewrites SIP messages and breaks calls. Forward the ports only from the provider's address if the router allows that.

2. **In the panel**, go to **System** → **Network (NAT)**. Enter the public IP address (**Detect** finds it), then **Save**. Asterisk applies it at once, without a restart. Calls already running with a provider may drop at that moment. Phones on the LAN are not affected.

If the public address changes (some internet connections get a new one now and then), enter the new one. Leave the field empty when the server is not behind NAT.

Check: the trunk shows **Registered**, an outside call has audio both ways, and a call from outside rings the phone.

| Problem | Likely cause |
|---|---|
| Trunk not registered | Port 5060 not forwarded, or the provider is blocked by a firewall |
| No audio, or audio one way | Ports 10000–10999 not forwarded, wrong public address, or SIP ALG still on |
| Calls drop after about 30 seconds | Wrong public address in the panel, or SIP ALG |

## 9. Call routes

Menu **Call routes**.

### Outbound routes

A number dialed on a phone that is not an extension goes to the first **active** route (lowest **Order**) whose pattern matches. Each route has:

- **Number patterns**: **Prefix (removed)** is dialed but not sent, **Number** is the pattern, **Add in front** is put before the number that is sent. In patterns, `X` = any digit, `Z` = 1–9, `N` = 2–9, `[1-5]` = a range, and `.` at the end = one or more digits.
- **Trunks**, tried from top to bottom: when a trunk is down, refuses the call or is full, the next one is used.

Example: prefix `9`, number `X.` means a phone dials `9` + the number, and the provider receives the number without the `9`.

### Inbound routes

A call from a provider to a **Number called** rings the chosen extension. The number must be written as the provider sends it (for example `02155550000` or `+982155550000`; the provider can tell you). The caller's number is shown on the phone.

Calls to other numbers go to the **default extension** in **Call settings** at the bottom of the page (`1001` at first). Choose **Refuse** to reject them.

### Call settings

- **Outside calls at the same time (all trunks)**: an overall limit; empty = no limit.
- Emergency numbers (`110`, `112`, `115`, `125`) are never blocked by a limit or a permission.

## 10. Call permissions

Each extension has an **Outside calls** setting in its dialog:

| Setting | May call |
|---|---|
| Internal only | Extensions only |
| Up to local (city) | + city numbers |
| Up to mobile | + mobile numbers (`09…`) |
| Up to national | + other cities (`0[1-8]…`) — the default |
| International too | + international (`00…` or `+…`) |

Emergency numbers always work. A call that is not allowed is refused with an announcement and written to the Asterisk log. Transferring a call does not get around the permission: a transfer can only go to an extension.

**Outside caller ID** (optional) is the number shown when this phone calls outside; empty = the trunk's caller ID.

## 11. Call records

Menu **Call records**, for admins and operators. Nobody can change or delete a record in the panel.

- Asterisk writes a record for every call into the database, also for calls that were not answered, were busy, failed or were refused. It uses its own database user, which can only add records.
- Each row is one call: time, direction (internal, outgoing, incoming), from, to, extension, trunk, result and talk time. When several trunks were tried, the result shows the number of attempts.
- Results: **Answered**, **No answer**, **Busy**, **Failed**, and the calls RaushPBX refused itself:
  - **Not allowed**: the call permission does not allow it;
  - **All lines busy**: a limit was reached;
  - **No route**: an incoming number without a route;
  - **Invalid number**.
- Filters: days, extension, number (any part of it), direction and result. The page refreshes every 5 seconds. Times are in your browser's time zone.
- **Download CSV** saves the filtered list (at most 100,000 calls), with times in your time zone.
- Records are kept **365 days**; older ones are deleted once a day. An admin can change this on the **System** page (30–3650 days).
- The content of calls is not recorded.

## 12. Update

```bash
cd raush-pbx
git pull --ff-only
./deploy/gen-secrets.sh        # adds keys that new versions need
sudo ./deploy/prepare-host.sh  # adds data directories that new versions need
docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d --build
```

Version 0.3 needs `RPBX_CDR_DB_PASSWORD` (call records); `gen-secrets.sh` adds it. From 0.3 on, the database asks for a password also from programs on the server itself (`deploy/postgres/pg_hba.conf`).

## 13. Backup

```bash
docker exec rpbx_db pg_dump -p 5482 -U rpbx rpbx > rpbx-$(date +%F).sql
cp .env rpbx-env-$(date +%F).backup
```

Keep both files together and in a safe place: the database without the matching `RPBX_SECRET_KEY` cannot decrypt SIP passwords.

## 14. Troubleshooting

| Problem | What to check |
|---|---|
| Panel does not open | Is the SSH tunnel window still open? `docker ps --filter name=rpbx_web` shows "Up"? Port 8480 on your computer already in use: use `-L 18480:127.0.0.1:8480` and open `http://127.0.0.1:18480`. |
| "Wrong username or password" | Check the user with `rpbx-admin list-users`; set a new password with `set-password`. |
| "Too many failed attempts" | Wait 15 minutes or run `set-password`. |
| Phone does not register | Is the phone on the LAN given in `RPBX_LAN_CIDR`? Is the extension enabled? Number and password exactly as in the panel? Run `docker exec rpbx_asterisk asterisk -rx "pjsip show endpoints"`. |
| Dashboard says Asterisk is not reachable | `docker ps --filter name=rpbx_asterisk`; `docker logs --tail 50 rpbx_asterisk`. |
| A change in the panel does not reach the phones | **System** page → **Apply configuration now**, or `docker exec rpbx_api rpbx-admin apply-asterisk`; then `docker logs --tail 50 rpbx_api`. |
| Trunk stays "Rejected by the provider" | Username and password exactly as the provider gave them? Some providers need the *Authentication username* or *From user* under Advanced settings. `docker exec rpbx_asterisk asterisk -rx "pjsip show registrations"` |
| Trunk stays "Not registered" | Can the server reach the provider? Address and port right? `docker logs --tail 50 rpbx_asterisk` |
| Outside call says the number cannot be dialed | The extension's call permission does not allow that number, or no outbound route matches it. The Asterisk log shows `RaushPBX call denied`. |
| Outside call says all lines are busy | A concurrent-call limit is reached, or every trunk of the route is down. |
| Calls connect without audio | The provider cannot reach the RTP ports; behind a router see *Behind a router (NAT)* in section 8. |
| Calls are missing from Call records | `docker exec rpbx_asterisk asterisk -rx "cdr show pgsql status"` should say *Connected*. Restarting the API reconnects Asterisk: `docker restart rpbx_api`. |
| Logs | `docker logs -f rpbx_api`, `docker logs -f rpbx_asterisk`, `docker logs -f rpbx_web` |
| Asterisk console | `docker exec -it rpbx_asterisk asterisk -rvvv` |

## 15. Host firewall (optional)

Asterisk accepts SIP only from `RPBX_LAN_CIDR` and the trunk providers, but the ports are still open on the host. `deploy/firewall/` adds its own nftables table (`inet rpbx`) that allows SIP and RTP from the LAN and the providers only, and leaves all other rules alone. The providers' addresses are taken from the trunks every 5 minutes (`rpbx-firewall-providers.timer`):

```bash
sudo ufw status verbose                      # note what is active today
sudo deploy/firewall/install.sh 192.168.1.0/24
# Some providers send audio from other servers than their SIP address; then allow voice from anywhere:
sudo deploy/firewall/install.sh 192.168.1.0/24 --rtp-from-anywhere
```

Before installing, make sure your SSH access (port 22) stays allowed, and afterwards test that SSH and other services on the server still work.
