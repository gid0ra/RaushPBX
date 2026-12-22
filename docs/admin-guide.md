# RaushPBX admin guide

**English** · [فارسی](admin-guide.fa.md)

This guide covers version **v0.1.0**: installing RaushPBX, opening the web panel, managing extensions and fixing common problems.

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
| System page (apply configuration) | ✓ | |

## 5. Dashboard

Refreshes every 5 seconds and shows:

- **Asterisk**: running or not reachable, version, time since start
- **Phones online**: how many enabled extensions have a registered phone
- **Server status**: API, database and Redis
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

## 8. Update

```bash
cd raush-pbx
git pull --ff-only
./deploy/gen-secrets.sh        # adds keys that new versions need
docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d --build
```

## 9. Backup

```bash
docker exec rpbx_db pg_dump -h 127.0.0.1 -p 5482 -U rpbx rpbx > rpbx-$(date +%F).sql
cp .env rpbx-env-$(date +%F).backup
```

Keep both files together and in a safe place: the database without the matching `RPBX_SECRET_KEY` cannot decrypt SIP passwords.

## 10. Troubleshooting

| Problem | What to check |
|---|---|
| Panel does not open | Is the SSH tunnel window still open? `docker ps --filter name=rpbx_web` shows "Up"? Port 8480 on your computer already in use: use `-L 18480:127.0.0.1:8480` and open `http://127.0.0.1:18480`. |
| "Wrong username or password" | Check the user with `rpbx-admin list-users`; set a new password with `set-password`. |
| "Too many failed attempts" | Wait 15 minutes or run `set-password`. |
| Phone does not register | Is the phone on the LAN given in `RPBX_LAN_CIDR`? Is the extension enabled? Number and password exactly as in the panel? Run `docker exec rpbx_asterisk asterisk -rx "pjsip show endpoints"`. |
| Dashboard says Asterisk is not reachable | `docker ps --filter name=rpbx_asterisk`; `docker logs --tail 50 rpbx_asterisk`. |
| A change in the panel does not reach the phones | **System** page → **Apply configuration now**, or `docker exec rpbx_api rpbx-admin apply-asterisk`; then `docker logs --tail 50 rpbx_api`. |
| Logs | `docker logs -f rpbx_api`, `docker logs -f rpbx_asterisk`, `docker logs -f rpbx_web` |
| Asterisk console | `docker exec -it rpbx_asterisk asterisk -rvvv` |

## 11. Host firewall (optional)

Asterisk accepts SIP only from `RPBX_LAN_CIDR`, but the ports are still open on the host. `deploy/firewall/` adds its own nftables table (`inet rpbx`) that allows SIP and RTP from the LAN only and leaves all other rules alone:

```bash
sudo ufw status verbose                      # note what is active today
sudo deploy/firewall/install.sh 192.168.1.0/24
```

Before installing, make sure your SSH access (port 22) stays allowed, and afterwards test that SSH and other services on the server still work.
