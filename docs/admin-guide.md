# RaushPBX admin guide

**English** · [فارسی](admin-guide.fa.md)

This guide covers version **v0.2.0**: installing RaushPBX, opening the web panel, managing extensions, connecting a telephone provider, call routes and permissions, and fixing common problems.

## 1. What you need

- A Linux server on your LAN with Docker Engine and the Docker Compose plugin, `git`, `openssl` and `nftables` (for the firewall)
- About 3 GB of free disk for the images
- SSH access to the server
- Free ports on the server: `5060/udp` (SIP), `10000–10999/udp` (voice), and on `127.0.0.1` only: `8480` (panel), `8481` (API), `8482` (ARI), `8483` (AMI), `5482` (PostgreSQL), `6382` (Redis). With the panel over HTTPS (section 25) also `443/tcp` and `80/tcp`

All RaushPBX containers, networks and volumes start with `rpbx`, so they can share a server with other services.

## 2. Install

```bash
git clone https://github.com/gid0ra/RaushPBX.git raush-pbx
cd raush-pbx
git checkout "$(git describe --tags --abbrev=0 origin/main)"   # the latest release
cp .env.example .env
nano .env                      # set RPBX_LAN_CIDR (your LAN, e.g. 192.168.1.0/24); check RPBX_DATA_DIR
./deploy/gen-secrets.sh        # fills every empty password/key with a random value
sudo deploy/prepare-host.sh    # creates the data directories, turns on the firewall (section 22)
docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d
docker ps --filter name=rpbx   # all rpbx_* containers should be "Up" (healthy)
```

The images are pulled ready-made from GitHub (`ghcr.io/gid0ra/raushpbx-*`), without a login; nothing is built on the server. Their digests are in `images.txt` of each release. To run the newest code from `main` instead, or your own changes, build from source:

```bash
deploy/up-from-source.sh
```

Run it again after each `git pull`. If only the API or the panel changed, Asterisk keeps running and calls go on. If Asterisk itself has to be replaced, the script installs nothing and says so; `deploy/up-from-source.sh --restart-asterisk` then does it, but not while there are active calls.

> **Back up `.env`.** `RPBX_SECRET_KEY` encrypts the SIP passwords in the database. If it is lost, the stored SIP passwords cannot be read any more.

## 3. First start

Show the one-time setup code on the server:

```bash
docker exec rpbx_api rpbx-admin setup-code
```

Then open the panel (section 4). A new installation shows the setup wizard: language and setup code, language and voice of the phone prompts (with a sample to listen to; section 12), admin account, phone networks and management networks (section 23), time zone, and whether to look for new versions once a day (only with the host service). Nothing is stored before the last step. To take over another server, choose **Restore from a backup** after the code (section 20). Give the server a fixed address first, or reserve its address in your router's DHCP settings. The code exists so that nobody else on your network can take over a new server; after 5 wrong codes an address must wait 15 minutes. The wizard is closed for good once any user exists.

Without the wizard, on the server (prints a random password once):

```bash
docker exec rpbx_api rpbx-admin create-user admin --role admin
```

Users are managed in the panel (section 4, **Users**). The same works on the server, also when nobody can sign in any more:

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

This works the same in Windows PowerShell, macOS and Linux. Then open **http://127.0.0.1:8480** in your browser and sign in. To open the panel on your network without a tunnel, see section 25.

- The menu is at the side; on a phone or tablet it opens with the button at the top. Pages that belong together (such as extensions and phones) share an entry and are switched with tabs. The menu shows only what you may open.
- The green menu beside the page has one entry for each subject; its pages are tabs at the top. On a phone the button ☰ opens the whole menu.
- The last row of the menu is the **user menu**: appearance (auto / light / dark), language (English / فارسی), **Change password**, **About RaushPBX** (version, license, source code, guide) and sign out. The browser remembers appearance and language. A new browser starts in the light theme; the round button at the top of every page switches between light and dark.
- After 5 wrong passwords the account is locked for 15 minutes. It counts for each address the attempts come from.
- **Change password** is for your own password, whatever your role. It needs your current password (wrong ones count like wrong logins) and a new one: at least 12 characters, not your user name, not an easy one such as `Password2027!`. Every other browser is signed out. Whoever forgot the password gets a new one from an admin (**Users**) or on the server with `set-password`.
- A session ends after 8 hours without use, and after 24 hours at most.

### Which installation is this?

- **Name:** **System** → **Status** → **Name of this installation**. It is shown in the user menu, first in the title of the browser tab, and on the sign-in page. Without a name only the user menu shows something: the name of the server.
- **Test installation:** for a copy you only try things with, set `RPBX_TEST_INSTALLATION=on` in `.env` and start again (`docker compose ... up -d`, only `rpbx_api` is replaced). Every page, also the sign-in page, then has the band **Test installation**. The mark is not part of the data: a backup of a real installation restored on a test server does not remove it, and a backup of a test server does not bring it to a real one. It is not on printed reports.

### Users

**System** → **Users**, for everybody whose role has the right **Users and roles**.

- **Add user:** choose a username and a role. The panel makes a password and shows it **once**. At the first sign-in the user has to choose their own; nothing else opens before that.
- **New password** does the same for somebody who forgot theirs. The old one stops working and the user is signed out everywhere.
- **Edit:** another role counts from the user's next click. Switching off **Active** signs the user out at once.
- **Delete** cannot be undone. The audit log keeps the name.
- Before adding, enabling, deleting, another role or a new password, and before changing a role, the panel asks for **your own** password, if you have not given it in the last 10 minutes.
- Nobody changes themselves here (the own password is in the user menu), or somebody who may do more than they may. The last active admin always stays.
- **Nobody can sign in any more?** On the server: `docker exec rpbx_api rpbx-admin set-password admin` prints a new password, `enable admin` switches a user on again, `create-user` makes a new one (section 3).

### Roles

| | Admin | Operator |
|---|---|---|
| Dashboard, extension list, CSV export without passwords | ✓ | ✓ |
| Create, edit, delete extensions; CSV import | ✓ | |
| Show, copy or renew SIP passwords; export with passwords | ✓ | |
| Trunk and route lists, trunk status, call settings (read-only) | ✓ | ✓ |
| Create, edit, delete trunks and routes; show trunk passwords; change call settings and permissions | ✓ | |
| Reports and call records: read, filters, Excel, CSV, print | ✓ | ✓ |
| Sounds and hold music (listen), voice menus, office hours, ring groups, queues (read-only) | ✓ | ✓ |
| Voicemail: mailboxes and message counts | ✓ | ✓ |
| Voicemail: listen to and delete messages; show or renew voicemail PINs | ✓ | |
| Replace phone prompts; upload, record, rename and delete sounds and hold music; create, edit and delete voice menus, office hours, ring groups and queues; change the time zone | ✓ | |
| System page (apply configuration, network (NAT), call record retention) | ✓ | |

Admin and Operator are fixed. For anything between them make a **role of your own**: **System** → **Roles** → **Add role**, or **Copy** beside a role and change the copy.

- For each section choose **Nothing**, **See** or **Change**. In **Reports**, "Change" is the mark **Followed up** on a low score of the survey.
- **Passwords and listening** are rights of their own: "Change" does not bring them. Without them nobody sees the password or PIN of an extension, its settings file for a phone, or the password of a trunk, and nobody hears voicemail. Somebody who may change extensions does see the password of an extension that they add themselves; a new password or PIN for an existing one needs the right. Who may change trunks but not see their passwords has to enter the password again to use another server address.
- **System** has parts that you can give one by one. Nobody can give more than they may do themselves, or change their own role.
- Only the role Admin has recordings (settings, listening, download, deletion), restoring a backup and the pass phrase of the backups.
- A change counts from the user's next click, without signing in again. A role that a user still has cannot be deleted, and the last active admin can neither be switched off nor get another role.
- New roles and changes are in the audit log, with the rights before and after. A right that a later version adds belongs to Admin until you give it to a role.
- Give a role to a user in **Users**, or on the server: `docker exec rpbx_api rpbx-admin set-role ali --role "Front desk"`.
- Roles are part of a backup. In a backup from before this version everybody is Admin or Operator, and a restore brings that back. Before you go back to a version without roles, give users with a role of your own the role Operator.


**New** and **Edit** on the pages of extensions, queues, ring groups, voice menus, office hours, trunks, call routes and phones open the settings beside the list (on a phone: over the page). **Save** is always in sight, and the panel asks before unsaved changes are lost.

## 5. Dashboard

Refreshes every 5 seconds and shows:

- **At the top**: calls today (with the same full hours of yesterday beside them), answered calls, calls being talked on now with the callers waiting in queues, and missed incoming calls. "Today" follows the time zone of the PBX (**Office hours** page). "–" means that the value is not known.
- **Kinds of calls today**: incoming, outgoing, internal and missed (striped); together they are all calls. "Incoming, not missed" appears when it is not known of some calls whether a person answered.
- **Needs attention**, the most serious first: Asterisk or another service not working, a trunk without a connection, a queue where callers wait and no member is free, extensions with a phone on the **Phones** page that are offline, the data disk (a warning above 80 %, a serious one above 90 %) and, for admins, backups, the panel's certificate and a new version
- **Calls by hour today**: a line for incoming and a dashed one for outgoing calls, up to now; point at an hour to see its numbers. Updated every minute.
- **Queues now** (only when there are queues): callers waiting, the longest wait, and one box for each member, in strong colour when the member is free. Open the line below it for the state of each member: free, ringing, on a call, paused or not available (see section 16). Above: the share of today's callers answered in time.
- **Calls in progress**: caller, who talks with them or which phones ring, the queue, ring group, menu or trunk, the state, and the time since the call began
- **Last calls** of today, with a link to all of them
- **Trunks**: the status of each provider connection (see section 8)
- **Server**: Asterisk (version, time since start), API, database and Redis, and the use of the processor, the memory and the disk with the data of the PBX
- **Registered phones**: how many enabled extensions are online and which are not, then number, name, address, phone or app, latency

Extension states: **Online** (registered and answering), **Not responding** (registered but the phone stopped answering, e.g. switched off), **Offline** (not registered), **Disabled**.

## 6. Extensions

Menu **Extensions**. Numbers are **1000–1999**.

- **New extension**: number and name. Leave the password empty to get a strong one. The password is shown once after saving; copy it into the phone.
- **Click a row** to see everything about the extension beside the list (on a phone, over the page): what is registered and from which address, its desk phone, what it may call, voicemail with its messages, the queues and ring groups it belongs to, and links to its report and its calls. The buttons below are in this panel; operators see it without them.
- **Password**: shows the current SIP password (every view is written to the audit log). **New password** creates a new one; the phone stops working until you enter the new password.
- **Edit**: opens the settings beside the list: name, number shown outside, outside calls (section 10), second call during a call, [who may call it](#who-may-call-an-extension), voicemail (section 17), and whether the extension is on. An extension that is off cannot register. A line next to **Save** says when something is not saved yet, and the panel asks before changes are lost. **Cancel** drops them.
- **Delete**: removes the extension; its phone stops working.

Changes reach Asterisk within a few seconds without dropping calls. If Asterisk rejects a change, the previous configuration is restored.

### Who may call an extension

At first everyone can call every extension. To protect one, for example that of a manager, open **Extensions** → **Edit** → **Who may call** and choose **Chosen people**:

- **Allowed to call**: extensions and ring groups. A ring group stands for its members; whoever joins the group later may call too, and whoever leaves it may not.
- **Everyone else goes to**: another extension (for example the secretary), the voicemail of this extension, or a message and then the end of the call. The message is the standard one or one of your **Sounds**.
- **Calls from outside**: the same place, straight to this extension, or a place of their own.

What you can rely on:

- The PBX knows the caller by the phone that is signed in, not by the number it shows. A call from a trunk is always "from outside", whatever number it brings.
- The rule holds on every way to the extension: dialled directly, through a voice menu, a ring group, an inbound route or a fallback. It also works while the panel is off.
- **Transfers**: the right of the person who transfers counts. So put the secretary in the list: the panel reminds you when the extension that takes the other calls is not in it. Somebody who may not call cannot get there by a transfer either.
- **Ring groups**: for a caller who may not call, only this member does not ring. If nobody else is left, the call goes to the fallback of the group.
- **Queues**: such an extension cannot be a member of a queue. If it is one already, the form says in which queue; take it out there first.
- A call is sent on only once. If the other extension is limited too, and the caller may not call it, the caller gets the voicemail of that extension, or the message.
- A phone that forwards its calls by itself (a setting in the phone) does not pass on a right: a forwarded call counts as not allowed.
- **Call records** show under the result where a call was redirected from.
- The CSV file of extensions does not contain this rule. An import leaves it as it is.

### Set up a phone or softphone

Yealink, Grandstream and Cisco multiplatform phones and the Linphone softphone can get these settings automatically (section 18). By hand:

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
number,display_name,password,enabled,call_waiting
1001,Reception,,true,default
1002,Sales,,true,default
```

| Column | Required | Rule |
|---|---|---|
| `number` | yes | digits, inside 1000–1999, not already used, once per file |
| `display_name` | yes | 1–64 characters, without `" < > ; \` |
| `password` | no | empty = generated; otherwise 16–64 characters with letters and digits |
| `enabled` | no | `true` / `false` (also `yes`/`no`, `1`/`0`); empty = true |
| `call_waiting` | no | `default`, `on` or `off` (section 9, *A second call during a call*); empty = default |

The file must be UTF-8, at most 1 MB and 2000 rows. After you choose the file, it is **checked first** and every problem is listed by row. Nothing is saved until the file is clean and you press **Import**. Fix the file and choose it again.

**Export CSV** downloads all extensions. **Export CSV with passwords** (admin) includes the SIP passwords and is written to the audit log; keep that file safe and delete it after use.

## 8. Trunks (outside lines)

A **trunk** connects RaushPBX to a telephone provider. Menu **Lines and routes** → **Trunks** → **New trunk**.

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
- The host firewall in `deploy/firewall/` (section 22) allows the LAN and the trunk providers.

### Behind a router (NAT)

When the server has a private address (for example `192.168.1.10`) and reaches the internet through a router, do both steps:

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

A call from a provider to a **Number called** goes to the chosen destination: an **extension** (it rings, and the caller's number is shown on the phone), a **voice menu** (section 13), a **ring group** (section 15), a **queue** (section 16), an extension's **voicemail** (section 17) or **Hang up**. The number must be written as the provider sends it (for example `02155550000` or `+982155550000`; the provider can tell you).

**Office hours** (section 14) are optional. With office hours, calls outside them and on holidays go to a second destination: **Outside office hours, calls go to**. Without them, the route works at all times.

Calls to other numbers go to the **default destination** in **Call settings** at the bottom of the page (extension `1001` at first). Choose **Hang up** to refuse them.

### Call settings

- **Outside calls at the same time (all trunks)**: an overall limit; empty = no limit.
- **Extensions get a second call while they are in a call**: on at first. Each extension can differ, see [below](#a-second-call-during-a-call).
- **Tell callers why a call did not work**: on in new installations; after an update it is off until you switch it on. See [below](#messages-when-a-call-does-not-work).
- **Survey after queue calls**: the main switch of the survey, off at first. See [Survey after a call](#survey-after-a-call).
- Emergency numbers (`110`, `112`, `115`, `125`) are never blocked by a limit or a permission.

### Messages when a call does not work

With **Tell callers why a call did not work** in the call settings, a caller hears a short message in the voice of the phone prompts instead of only a tone:

| Case | Message |
|---|---|
| The extension is in a call, or its phone refuses the call | It is in a call, please call later |
| Nobody picks up within 30 seconds | Nobody answers, please call later |
| The phone is off or not registered | It cannot be reached, please call later |
| The trunks of the route have reached their own limit | All lines are busy. The call list shows **All lines busy** |

- An extension with voicemail sends the caller there, without a message.
- Calls that came through a voice menu, a ring group or a queue go on as before, without a message. When a colleague transfers a caller to an extension that cannot be reached, the caller hears it.
- The call is not answered for the message, so a caller from outside does not pay for it.
- English says "extension 1 0 0 1 is unavailable" with the prompts of Asterisk. Your own sentences go into `rpbx-busy`, `rpbx-no-answer` and `rpbx-offline` (**System** → **Phone prompts**). If the chosen voice lacks one of them, callers hear only the tone; the panel then names the missing message next to the option.

### A second call during a call

An extension that is in a call can get a second one: the phone shows it, and the user can put the first call on hold. Switch this off for all extensions in the **Call settings** above, or for one in its settings (**Extensions** → **Edit** → **Second call during a call**: as in the call settings, on or off). It is the PBX that decides, so it works the same for every phone and app, also with two devices on one extension.

When it is off, an extension counts as busy while it has any call: talking, on hold, ringing, or a call it makes itself. Then:

| A call comes | What happens |
|---|---|
| directly, from a voice menu, from outside or by transfer | With voicemail: the "busy" greeting, then a message. Without: a sentence that the extension is in a call, then the busy tone. A caller from outside does not pay for it, unless a voice menu or queue has taken the call before. The call list shows **Busy** |
| from a ring group | Only the free members ring. When none is free, the next destination of the group follows at once |
| from a queue | The member is not rung and the caller waits. A queue never rings a member who is in a call, also when this setting is on |

Calls the extension makes itself always work, so holding a call, asking a colleague and transferring are the same as before. If the phone has its own switch for call waiting, leave it on.

## 10. Call permissions

Each extension has an **Outside calls** setting (**Extensions** → **Edit**):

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

Menu **Reports**, tab **Call records**, for everybody whose role sees the reports. Nobody can change or delete a record in the panel.

- Asterisk writes a record for every call into the database, also for calls that were not answered, were busy, failed or were refused. It uses its own database user, which can only add records.
- Each row is one call: time, direction (internal, outgoing, incoming), from, to, voice menus, extension, trunk, result and talk time. When several trunks were tried, the result shows the number of attempts.
- **Voice menus** shows the menus the call passed, with the keys pressed, then the extension reached, for example `Main menu (1) → 1001`. "no key" means the caller pressed no valid key and the menu's fallback was used.
- Results: **Answered** (a person picked up; a caller who hangs up in a voice menu or while waiting in a queue is **No answer**), **No answer**, **Busy**, **Failed**, **Voicemail** (the caller reached a mailbox), and the calls RaushPBX refused itself:
  - **Not allowed**: the call permission does not allow it;
  - **All lines busy**: a limit was reached;
  - **No route**: an incoming number without a route;
  - **Invalid number**: the number does not exist here. The caller hears a message in the language of the phone prompts, and the call ends.
- **PBX service** is a call to the PBX itself, such as the echo test (600) or voicemail (`*97`). **Unknown** means the PBX took the call and nothing recorded says whether a person answered; it does not count as answered.
- **Score 4 of 5** under the result: what the caller answered in the [survey after a queue call](#survey-after-a-call).
- **Redirected from 1001 to 1002** under the result: the caller [may not call](#who-may-call-an-extension) 1001 and was sent on.
- Calls to the PBX itself are in the list, but not in "calls today", the answered calls or any other count; they are shown apart.
- Filters: days, extension, number (any part of it), direction, result and voice menu. For up to 31 days the page refreshes every 5 seconds; a longer period only when you open it again. Days and times are those of the PBX, whatever the time zone of your computer; its name is below the filters. The same goes for every time in the panel.
- When you come from a number of a report, a line above the list says which calls are shown; **Remove** takes this extra filter away. The filters are in the address of the page, so a link to it shows the same list.
- **Download Excel** and **Download CSV** save the filtered list (at most 100,000 calls), with the same times.
- Records are kept **365 days**; older ones are deleted once a day. An admin can change this under **System** → **Calls and phones** (30–3650 days).
- What is said in a call is recorded only when an admin has switched this on; see [Recordings](#recordings).

### Recordings

Menu **Recordings**, only for admins: an operator sees no recording, no button and no filter. At first nothing is recorded.

**Before you begin:** in many countries people must know that their call is recorded, or must agree. Check the law that applies to you and tell your staff and callers. RaushPBX does not play an announcement yet.

**What is recorded**
- **Recording settings** → **Record all calls** is the main switch. It asks you to confirm that recording is allowed.
- Each extension and each queue can have a rule of its own (**Edit** → **Recording of calls**): as in the settings, **always**, **on request** or **never**. In one call **never** wins over everything else, then always, then on request. While somebody with "never" is in the call, nobody is recorded; the list and the player say so.
- **On request**: the person with this rule presses `*1` during the call to start, and again to stop.
- Recording begins when two people talk. Ringing, voice menus, hold music of a queue, voicemail and calls to the PBX itself (`600`, `*97`, `*77`) are not recorded. A transferred call stays one recording.
- A new rule is used from the next call on.

**Listen and download**
- The play button is in **Recordings** and next to each call in **Call records**. Each side has its own colour. You can download one file with everybody, or a ZIP file with one file for each side.
- Every listen, download and deletion is written to the audit log.
- A recording shows up some seconds after the call; a long one takes longer, because it is compressed at low priority.
- The files are Ogg Opus. Safari plays them from version 18.4 on; download the file for an older one.

**Space and time**
- Recordings are deleted after the number of days in the settings (90 at first), and never later than the call record. Two people need about 32 MB for an hour.
- At 80 % of the limit in GB the panel warns. When the limit is reached, or less than 3 GB is free on the disk, new calls are not recorded; **the calls themselves go on**.
- After a power cut the part that was already written is kept and marked as **incomplete**.
- Recordings are in the backups only when you choose this ([section 20](#20-backup-and-restore)).

**Good to know**
- Somebody who is on hold is still recorded.
- In a three-way conference made by the phone itself, the phone mixes the voices: a person with "never" can then be heard in the recording of the person whose phone makes the conference.
- When the main switch is turned off during a call, that call can be recorded until it ends.

### Sales manager's report

Menu **Reports**: **Summary**, **Queues**, **Extensions**, **Hours** and **Trends and satisfaction**. Choose a period at the top (at most 366 days); the tabs keep it. In Persian, "this month" and "last month" are Shamsi months. Every number is compared with the period before: as many days, right before the first one. Nearly every number is a link to the list of exactly the calls it counts; averages and talk times are not.

A long period with many calls takes some seconds; the panel then says "Calculating…". Only a few long reports run at the same time, so that calls and phones are not slowed down. When too many wait, the panel asks you to try again in a moment.

**No data** is not zero: it means nothing was stored about that time. Calls are known from the first call record on, and what happens in queues only from the day it is stored (v0.9). When the period before is not stored completely, there is nothing to compare with.

What the numbers mean:

| Number | Counted |
|---|---|
| **Incoming calls** | Calls from outside, one each, whatever they passed. Calls to the PBX itself (600, `*97`, `*77`) are in no number of the report. |
| **Answered** (rate) | Incoming calls a person took ÷ incoming calls whose result is known. Hearing a voice menu, the music of a queue or a mailbox is not an answer. |
| **Missed** | Incoming calls no person took. The same as the sum of **Where were calls lost?** |
| **Where were calls lost?** | The last place a missed call reached: a queue, a voice menu, a phone or ring group nobody picked up, voicemail (also when no message was left), or refused by the PBX (no route, all lines busy). |
| **Entered** (queue) | Calls that joined the queue. A call that passed two queues is in both rows, and once in **All queues**. |
| **Hung up waiting** | The caller hung up before anybody answered. |
| **Left without answer** | The longest waiting time was over, or no member was there, and the call went on to the queue's fallback. |
| **Could not join** | The queue was full or had no member; not part of **Entered**. |
| **End not known** | The call entered, but its end was not stored, for example because Asterisk stopped. |
| **Average wait** | From joining the queue to its end there, for all calls that entered. |
| **Answered under 20 s** | Of the calls answered in the queue, those that waited less than this. An admin sets the time below the **Queues** page (5–600 seconds); it applies to everybody and to old periods too. |
| **Rang, not picked up** (member) | Calls that rang at this member until the ringing time was over. When a colleague was faster, or the member took the same call later, it does not count. |
| **Calls taken** (extension) | Calls answered at this extension. |
| **Not taken here** | Calls that reached this extension and were not answered there, also when a colleague took them. |
| **Nobody took it** | Of these, the calls nobody answered at all. |
| **Calls made** | Calls to outside and to colleagues, with their results below. |
| **Where calls came from** | The last queue or ring group before the extension; **Direct** when there was none. |
| **Talk time** | From the answer by a person to the end; waiting and voice menus are not in it. |

**Trends and satisfaction** shows, for all calls or for one queue:

| Chart | Counted |
|---|---|
| **Busiest hours of the week** | Incoming calls (with a queue: calls that entered it) per weekday and hour. For more than 7 days it is the average: calls ÷ how often this weekday is in the period, without days before the first record and days to come. The link opens all calls of the cell. "–" means that the period has no such weekday with data. |
| **Length of conversations** | Answered incoming calls (with a queue: calls answered there) by talk time. Exactly one minute is in "1–3". |
| **Answer rate** | The same rate as on the summary page, for the 8 weeks or 12 months up to the end of the period. With a queue: answered ÷ entered. Weeks begin on Monday and in Persian on Saturday; in Persian months are Shamsi. `*` and an empty dot: the week or month is not finished, or only a part of it is stored. |
| **Answered under 20 s, over time** | Calls answered in time ÷ calls answered in queues, per day (per month for more than 92 days). The weakest day is named only if at least two days have 10 or more answered calls. |
| **Comparison of members** | Per queue member: calls answered and their share of all calls answered in the queue, calls that rang and were not picked up, average talk time, and **Average time to answer**: how long the phone rang before this member picked up (not the caller's whole wait). With all queues, each call counts once. Sorted by name until you click a heading. |

The line charts do not begin at 0 %: the lowest value of the scale is written beside them.

**Customer satisfaction**, on the same page, comes from the [survey after a queue call](#survey-after-a-call). Without a survey in the period there is only one sentence.

| Number | Counted |
|---|---|
| **Average** | All scores of the period, added up and divided by their number. It is never made from the averages of members or days. |
| **Scores from answered calls** | The answered calls are those in which the survey was played or could have been, so also those in which the caller hung up first. The percentage is the share of them with a score. |
| **Passed on by the member** | Calls that were transferred and had no survey afterwards. They are not in the answered calls above. |
| **Answered without a survey** | The survey was switched off then, or the call came from an extension. Not in the answered calls above either. |
| **Score 5 to 1** | How many callers pressed this key, and their share of all scores. |
| **Average score** of 8 weeks or 12 months | Up to the end of the period. A week without a score is a gap, not 0. |
| **Scores by member** | The score belongs to the member who picked up last. With fewer than 10 scores the average is grey: too few to judge. |
| **Low scores to follow up** | Scores of 1 and 2, the open ones first. The time opens the call. At most 200 are listed. |

- Every call counts once. If it was answered in several queues, the last one with a survey counts; with one queue chosen, only what happened there.
- Call the customer back, then press **Followed up**: everybody sees who did it and when, and it is written to the audit log. If two people press it, the first one stays. **Undo** opens it again. Users who can only read see the list but cannot mark.

- **Download Excel** saves the whole period: summary with the period before, days, hours, extensions, queues and members, with Shamsi and Gregorian dates. The sheet **Charts** has real Excel charts of the numbers in the same file: incoming calls per day, answer rate of 8 weeks and 12 months, answers in time per day, length of conversations, the calls and talk time of the queue members, and the scores of the survey. You can edit them, and they change with the numbers. The hours of the week are a table with colours, because Excel has no such chart. The file looks back 12 months, so with very many calls it takes a few seconds longer.
- **Print or PDF** prints the page without the menu and filters, always in light colours, with the table of every chart. Choose "Save as PDF" in the print window for a file; its name says which report, queue or extension and which period.

## 12. Sounds

Menu **Sounds**: the greetings and announcements that voice menus play.

- **New sound**: give it a name (for example "Welcome") and, if you have one, an audio file. WAV, MP3, OGG, M4A or FLAC; at most 10 MB and 5 minutes. The server converts it for the phones.
- Each sound can be played in the browser. **Upload** replaces its audio, **Rename** changes the name, **Delete** removes it. A sound that a voice menu uses cannot be deleted; change the menu first.
- **Record by phone**: choose an extension. For the next 10 minutes that phone can dial `*77`: speak after the beep and press `#`. Then press `1` to keep the recording, `2` to listen to it again or `3` to record again. The new audio shows in the list a few seconds after you keep it. Only one recording can be open at a time, and only the chosen extension can use `*77`. **Stop recording** closes it early.
- The sound files are kept in `RPBX_DATA_DIR/asterisk/sounds`.

### Hold music

Menu **Hold music**: what callers hear while they wait in a queue, and what the other side hears when a phone puts a call on hold. Until you choose, a new installation plays the **Handpan**, and an installation from before v0.10 keeps the standard music of Asterisk.

- **Ready-made music**: Handpan, Saxophone and Harmonica are part of RaushPBX. They cannot be changed or deleted, and count neither for the 100 MB nor for the backup. If they are not there, this build has no music files ([backend/music/README.md](../backend/music/README.md)).
- **New music**: give it a name, then add one or several tracks. WAV, MP3, OGG, M4A or FLAC; each at most 20 MB and 10 minutes, at most 20 tracks for one music. The server converts them for the phones and makes them equally loud, a little below the voice of the system.
- **Use only music that you may play to callers.** Buying a song or finding it on the internet does not give this right.
- The tracks play in the order of the list (↑ and ↓ change it) or with **Shuffle the tracks** in a mixed one.
- Choose the music of a queue in the settings of the queue (**Queues**), and the **Music for calls on hold** on this page, for the whole system.
- A change needs no restart and cuts no call: a caller who is waiting keeps the old music, the next one hears the new.
- Your own music together may take 100 MB, about 100 minutes; the page shows how much is used. It is part of every backup, and an update does not touch it.
- Music that a queue or calls on hold play cannot be deleted; the page shows where it is used.

### Language and voice of the phone prompts

**System** → **Calls and phones** (admins): what callers and your own phones hear from the system itself, such as the position in a queue, voicemail and refused calls.

- Choose the language, then one of its voices. **Listen** plays a short sample as it sounds on a phone.
- The change needs no restart. A call in progress keeps its voice; the next call has the new one.
- If a prompt is missing in a voice, the whole sentence comes from another voice of the same language, or else in English. One sentence never has two voices.
- An installation from before v0.10 keeps its English prompts until an admin chooses something else. The dashboard mentions it once; **No, thanks** ends that.
- Your own greetings (above) do not change with this setting.
- Only voices that are part of the installed version are offered. If only English is there, this build has no voice packages ([backend/voices/README.md](../backend/voices/README.md)).

### Replace single prompts

**System** → **Phone prompts** (admins): every sound the system itself plays, with the words to say and how to say them.

- Choose the voice. The list can show one area (queue, voicemail, numbers …), only the replaced prompts, or only those that are **not recorded yet**.
- **Listen** plays the sound in use. **Replace** takes a WAV, MP3, OGG, M4A, FLAC, ULAW, ALAW, GSM or G722 file; at most 10 MB and 60 seconds. Best is WAV, 48 kHz, one channel, from a quiet room.
- Instead of a file you can **record with the microphone of the computer** (only when the panel is opened with https) or **on a phone**: allow one extension, dial `*77` on it within 10 minutes, speak after the tone and press `#`, then `1` to keep it. The recording appears in the same window.
- After the upload you hear two versions: **prepared for the phone** (same loudness as the other prompts, silence at both ends cut) and **as uploaded**. The panel says when a file looks too quiet, distorted, noisy, cut off, or much longer or shorter than usual. Callers hear the new sound only after **Use this sound**, from the next call on. A sound that is not confirmed is deleted after an hour.
- **Previous version** swaps the last two versions. **Back to default** uses the sound of the voice package again; your own is kept as the previous version.
- Numbers, weekdays and other **pieces of sentences** wait until all pieces have a sound of your own. Otherwise one sentence would have two voices.
- **Download the recording sheet**: an Excel file for a speaker with the number, file name, words and tone of every prompt, and the settings for recording. With the filter **not recorded yet** it has only the missing ones.
- Your files are in `RPBX_DATA_DIR/asterisk/sounds/prompts`; they are part of the backup, and an update does not touch them.

### Add a voice of your own

For a complete set of recordings, for example of a speaker. Same page, **Add a voice**: name, language, speaker, source and license. You need the right to use the recordings.

1. The new voice is empty. Choose it in the list and press **Upload a ZIP file** (at most 100 MB, 3000 files), or replace prompts one by one.
2. Names of the files: the name of the prompt (`vm-goodbye.wav`, numbers in a folder `digits`), or its number in the list with three digits (`001.wav`). A folder with a language code is respected (`pr` is read as `fa`). Other files are ignored.
3. The panel checks every file and shows a report: which prompts will be used and which of them replace a sound, what is still missing, files that belong to no prompt, two files for one prompt, and sounds that look too quiet, noisy or cut off. You can listen to each one.
4. **Use these sounds** takes all of them over in one step. Until then nothing is changed; a ZIP file that is not used is deleted after about an hour. The sounds of before are kept as the previous version.
5. Callers hear the voice only after you choose it in **System** → **Calls and phones**.

A prompt that your voice does not have comes from another voice of the same language, always the whole sentence. **Delete this voice** removes the voice and its sounds; first choose another one for callers if it is in use.

A ZIP file with a password, links, unsafe names or another ZIP file inside is refused.

## 13. Voice menus

Menu **Voice menus**. A voice menu (IVR) answers the call, plays a greeting and sends the caller on by the key pressed.

- **Number**: 2000–2099. Dial it from a phone on the LAN to try the menu. A menu is reached from outside by an inbound route (section 9).
- **Greeting**: a sound with audio. Without a greeting the menu waits in silence.
- **Keys**: each of `0`–`9`, `*` and `#` goes to an extension, a voice menu (also this menu again), a ring group, a queue, an extension's voicemail, **Hang up**, or **Repeat the menu**.
- **Callers may dial an extension number directly**: the caller can also type an extension number while the greeting plays.
- **Wait for a key**: 1–30 seconds after the greeting. **Tries**: how often the greeting plays when no valid key comes (1–5). **Sound after a wrong key or no key** is optional.
- **When no valid key is pressed**: where the call goes after the last try: an extension, a voice menu, a ring group, a queue or hang up.
- A call can pass at most 20 menus, ring groups and queues together; then it is ended (so two menus that send calls to each other cannot loop forever).
- A menu that something still uses (another menu, an inbound route or the default destination) cannot be deleted. The same is true for an extension that a menu sends calls to.

## 14. Office hours

Menu **Office hours**. Office hours decide where an inbound call goes in and outside working time.

- **Time zone** at the top of the page is used for all office hours, the call list, the reports and every time in the panel (`Asia/Tehran` by default).
- Each entry has a **Name**, one or more **open** time ranges, and **Holidays**. A range has days (the week starts on Saturday) and a time **From** and **To** as `HH:MM`. The end is not included: `08:00` to `16:00` is closed from 16:00. `24:00` means the end of the day.
- New office hours start as Saturday–Wednesday 08:00–16:00 and Thursday 08:00–12:00; change them as you need.
- **Holidays** are closed all day. In Persian, the Solar Hijri date is shown next to each holiday.
- The list shows whether each entry is **open now**.
- Use them in an inbound route: choose the **Office hours** and where calls go **outside office hours**. Office hours that a route uses cannot be deleted.

## 15. Ring groups

Menu **Ring groups**. A ring group rings several extensions for one number, for example a sales team.

- **Number**: 2100–2199. Phones on the LAN dial it directly; from outside it is reached by an inbound route, a voice menu key or a fallback.
- **Members**: up to 20 extensions, in ring order. Use the arrows to change the order. Disabled extensions do not ring.
- **How they ring**: **All together**: every phone rings and the first to answer takes the call. **One after another**: the phones ring one at a time in list order.
- **Ring time**: 5–120 seconds; for all phones together, or for each phone in turn.
- **If nobody answers**: an extension, a voice menu, another ring group, a queue or hang up. A group cannot fall back to itself.
- A ring group that something still sends calls to cannot be deleted, nor can an extension that is a member or the fallback of a group.
- In **Call records** the group shows in the path, and the extension column shows who answered.

## 16. Call queues

Menu **Queues**. In a queue, callers wait with music on hold until a member is free, for example for support.

- **Number**: 2200–2299, reached like a ring group.
- **Members**: up to 20 extensions. A member whose phone is not registered is skipped. An extension that only chosen people [may call](#who-may-call-an-extension) cannot be a member.
- **Who gets the next call**: **All free members** (all ring together), **In list order**, **Take turns**, **Idle the longest**, **Fewest calls** or **At random**.
- **Ring time**: how long a member's phone rings on each try (5–120 seconds); then the next one is tried, until the caller has waited the **Longest wait** (10–3600 seconds).
- **Most callers waiting**: 0 = no limit. **Rest after a call**: a member gets no new call for this many seconds after one ends.
- **Music on hold** while waiting, and **which music**: the standard music (the free music that comes with Asterisk), ready-made music or your own (**Hold music**, section 12). Switched off, callers hear ringing.
- **Tell callers their place in the queue**:
  - **Never**: only music or ringing.
  - **Only when all members are busy**: if a member is free, the phone rings at once. If not, callers hear once that all are busy, then their place, and again every 30 seconds. English has no recording of the first sentence: without your own (**System** → **Phone prompts**, `rpbx-queue-all-busy`) it is left out. Without music on hold it is played only if all are busy when the call comes in.
  - **Always**: callers hear their place first, also when a member is free. The phone rings a few seconds later.
  - A member who becomes free during an announcement is called after it.
- **When nobody can take the call**: used after the longest wait, when the queue is full, and at once when no member is available (for example no phone is registered).
- The dashboard shows the callers waiting and the state of every member. The counts of answered and abandoned calls start again when Asterisk restarts.
- Deleting is refused while something still sends calls to the queue.

### Survey after a call

After a call in a queue, callers can be asked for a score from 1 (very poor) to 5 (excellent). Nothing is asked until you switch it on in two places:

1. **Call routes** → **Call settings** → **Survey after queue calls**: the main switch.
2. **Queues** → the queue → **Ask callers from outside for a score**.

Both can be switched on only when the chosen voice has the three sentences of the survey (`rpbx-survey-ask`, `rpbx-survey-thanks` and `rpbx-survey-invalid`, see **System** → **Phone prompts**). If you later choose a voice without them, no survey plays.

How it goes: the member says goodbye and **hangs up first**. The caller then hears the question and presses one key, which also works while the sentence is still playing. After a wrong key, or no key within 7 seconds, they are asked once more; then the call ends. Anyone can simply hang up. The member is free at once and does not wait for the survey.

| Case | Survey |
|---|---|
| A caller from outside, the member hangs up first | yes |
| The caller hangs up first | no |
| A call from an extension | no |
| The member transferred the call to an extension | no: it would not be clear who is judged |
| The member transferred the call to another queue | the setting of that queue counts, and the score belongs to the member who picked up there |
| The member first spoke with a member of another queue and then handed over | no |
| Nobody picked up in the queue | no |

- The score is shown with the call in **Call records**; averages and low scores are in **Reports** → **Trends and satisfaction**. Scores are kept as long as the call records and are in the backup.
- A recording ends with the conversation; the survey is not recorded. Its seconds count in the length of the call, but not as talk time.
- Ask your staff not to ask for a good score, and to let the caller hear the question: the survey starts only when they hang up first.

## 17. Voicemail

Turn on **Voicemail** in an extension's settings (**Extensions** → **Edit**, or when you create it). Then a call the phone does not answer goes to the extension's mailbox: after 30 seconds of ringing, at once when the phone is busy (the caller hears a "busy" greeting), and at once when no phone is registered.

- **PIN**: 4–8 digits. Leave it empty and one is created for you. A PIN that is easy to guess is refused: the extension number, one digit repeated (`1111`), or a run up or down (`1234`, `9876`). **Voicemail PIN** in the extension list shows it (every view is written to the audit log) and can create a new one.
- **On the phone**: dial `*97` and enter the PIN to hear the messages, record greetings, or change the PIN (a PIN changed on the phone is saved in the panel too, with the same rules). A phone can only open its own mailbox. The voice prompts are the standard Asterisk prompts in **English**.
- Phones that support it show a message light when there are new messages.
- A message is at most 3 minutes; a mailbox keeps at most 100 messages. Messages are not sent by email.
- **Voicemail** is also a destination: an inbound route, a voice menu key, or the fallback of a menu, ring group or queue can send calls straight to an extension's mailbox. Only extensions with voicemail are listed.
- Menu **Voicemail** shows every mailbox with its new and heard messages. Who may listen opens a mailbox to play messages in the browser (playing a new message marks it heard; every listen is written to the audit log), and mark them heard; deleting needs "Change" for voicemail. Operators see the counts only.
- In **Call records** these calls have the result **Voicemail**.
- Turning voicemail off keeps the messages; deleting the extension deletes its mailbox. An extension whose mailbox something still sends calls to cannot be deleted.

## 18. Phones and provisioning

Menu **Phones**. RaushPBX writes each desk phone's settings (extension, name, SIP password, server, voicemail key `*97`, time server and time zone) and the phone fetches them over the LAN. Who may change phones does so here; links, settings files and passwords need a right of their own (section 4, Roles).

**Supported**

| Brand | Models | File the phone asks for |
|---|---|---|
| Yealink | T3x, T4x, T5x and other SIP models | `<mac>.cfg` |
| Grandstream | GRP, GXP and other SIP models | `cfg<mac>.xml` |
| Cisco multiplatform (3PCC / MPP) | 6800, 7800, 8800 with multiplatform firmware, SPA5xx | `<mac>.xml` |
| Cisco 79xx (SIP firmware, over TFTP) | 7941/7961, 7942/7962, 7945/7965, 7970/7975 | `SEP<MAC>.cnf.xml` |
| Cisco 79xx (SIP firmware, over TFTP) | 7940/7960 | `SIP<MAC>.cnf` |
| Other | any SIP phone | none: the panel shows the settings to type in |

The older Cisco 79xx phones are described under *Cisco 79xx over TFTP* below.

**Phones tested with a real device**

| Brand | Model | Firmware | Date | Tested |
|---|---|---|---|---|
| Grandstream | GXP1625 | 1.0.7.81 | 2026-12-29 | Automatic setup, new settings after switching off and on (also another extension), registration, echo test (600), two-way calls, hold, transfer, registration again after a restart, password of the web page set from the panel |
| Cisco | 7940 | P0S3-8-12-00 (SIP) | 2026-12-29 | Settings over TFTP, registration, two-way calls, hold, transfer |

Yealink and Cisco multiplatform have not been tested with a real phone yet, neither the automatic setup nor the password of the web page. They and all other models follow the makers' documents and are tested with simulated phones only.

**Add a phone**: **New phone**, then the MAC address (on the label under the phone or in its menu), the brand, the model (optional), the extension and a note. Each extension can be on one phone; an extension with a phone cannot be deleted. **Import CSV** takes many phones at once: columns `mac,vendor,model,extension,label,firmware,more_extensions` (`vendor` is `yealink`, `grandstream`, `cisco-mpp`, `cisco-79xx` or `generic`; the last two are optional; `more_extensions` holds the extensions of the further lines, separated by spaces, `-` for a line without one); the file is checked first and nothing is saved while it has errors. **Export CSV** saves the list.

**Several extensions on one phone**: the Grandstream GXP1625 and the Cisco 7940 can have **two**; the form then shows a field for each line. Enter the model for this, because a phone of another or unknown model gets one. Each extension rings on its own line, calls with its own number, and keeps its own voicemail and **Second call during a call**. After you add or remove one, the phone has to fetch its settings again (see **Give a phone another extension** below); a removed extension is switched off in the phone by that fetch. To change to a model with fewer lines, first set the other lines to **No extension**.

**Set up the phone**: **Set up** on the phone's row shows its **provisioning link** (`http://<pbx>:8485/p/<code>/`) and where to enter it:

- Yealink: web page → Settings → Auto Provision → **Server URL**: the link. Save, then **Auto Provision Now**.
- Grandstream: web page → Maintenance → Upgrade and Provisioning → **Config Via** HTTP, **Config Server Path** the link without `http://` and without a `/` at the end (the panel shows it that way). Save, then **Start** next to **Provision**.
- Cisco multiplatform: web page (admin, advanced) → Voice → Provisioning → **Profile Rule**: the link followed by `$MA.xml`, as shown. Submit, then resync.

The settings written to the phone contain the link, so the phone knows where to fetch them again. After a change in the panel (for example a new SIP password or another extension), the phone has to fetch them again: a Grandstream phone when you switch it off and on, the others when you start provisioning on the phone's web page again, as above. **Last fetch** in the list shows whether it did.

**Give a phone another extension**: **Edit** on its row, choose the extension, **Save**. The phone keeps its link; nothing has to be entered again. Until it has fetched its new settings it goes on working with the old extension, and the list shows **Old settings** at the phone. This also appears after a new SIP password, another name, voicemail on or off, or another PBX address, and it goes away when the change is taken back.

Beside the list a panel then shows the next step for the brand and watches the phone:

| Brand | Next step |
|---|---|
| Grandstream | Switch the phone off and on |
| Cisco 7940/7960 | **Send settings to the phone**, or by hand as the other 79xx |
| Other Cisco 79xx | **Open the phone's file**, then switch the phone off and on |
| Yealink, Cisco multiplatform | Start the provisioning on the phone's web page |
| Other | Enter the new settings on the phone by hand |

- **Send settings to the phone** tells a registered phone over SIP to fetch its settings and restart. It is there only for models whose maker describes it (Cisco 7940/7960 with SIP firmware). It is not possible during a call, and the phone must have the same network address as when it last fetched its settings, because the file holds a password. It reaches only this phone, not other devices of the extension. The panel says **fetched** only when the phone has really asked for its file; after 5 minutes without that it shows the way by hand.
- When the phone has fetched its new settings, RaushPBX ends its registration with the old extension. Other devices of the old extension stay registered. The old extension can then get another phone.
- Fetched does not mean registered: the panel shows both.

**Grandstream: switching off and on is enough.** The settings tell the phone to ask for its file whenever it starts. A phone that was set up before version 0.9 needs **Provision** → **Start** on its web page once to get this option.

The same option makes the phone look for new firmware. So that no phone takes firmware from the internet by itself, the settings make the PBX the phone's firmware server (**Firmware Server Path** `<pbx>:8485/fw`), and the PBX has none. A firmware server you entered on the phone is replaced. To update a phone, upload the firmware file on its web page. A DHCP server that sends option 43 or 66 can still send the phone to another server (**Allow DHCP Option 43 and Option 66 to Override Server** on the phone).

**Security of the links**

- The provisioning server (`rpbx_prov`) listens only on the PBX's LAN address, port **8485**, plain HTTP, and answers only the phone networks (section 23). Anyone on the phone LAN who has a phone's link can read that phone's SIP password: keep phones on their own network or VLAN if you can, and do not share links.
- Each phone has its own random link and gets only its own file. A phone whose identity (User-Agent) shows a different MAC is refused. An address that tries 20 unknown links within 10 minutes is blocked for 10 minutes; every address may ask at most 60 times a minute.
- Every fetch is written to the audit log; the list shows when and from which address each phone last fetched its settings.
- **New link** makes a new link at once (the old one stops working: enter the new one on the phone). **Remove link** stops provisioning for the phone; it keeps the settings it has.
- **Show settings file** shows the file with the SIP password (every view is written to the audit log).

**Password of the phone's web page** (Yealink, Grandstream and Cisco multiplatform; user name `admin`): in the phone's form (**New phone** or **Edit**) type a password or press **Generate**. Empty means that RaushPBX does not touch the password the phone has. Under **System** → **Calls and phones** an optional **default password** can be set for all phones without a password of their own; it is off at first, and a phone's own password always comes before it.

| Brand | Accepted |
|---|---|
| Grandstream | 6 to 25 characters |
| Yealink | 8 to 32 characters, three of the four kinds (small letter, capital letter, digit, sign), at most 3 equal characters in a row, no `:` `#` `"` `'` |
| Cisco multiplatform | 8 to 127 characters, three of the four kinds |

Spaces are never accepted. The default password must fit all three brands (8 to 25 characters). The limits come from the makers' documents; Cisco's are written for the 9800 and 8875, so check them on an older model.

- A new password reaches the phone **at its next provisioning** (Grandstream: switch the phone off and on; others: start it on the phone, see *Set up the phone*). The panel shows whether the phone has fetched its file since the last change. It cannot see whether the phone took the password: try to sign in on the phone's web page.
- **Remove password**, or turning the default off, does not change the phone: the previous password stays on it. RaushPBX forgets it, so note it down first.
- Only admins can see or change these passwords. Every view and change is in the audit log, without the password. They are stored encrypted, move with backups, are not in the CSV export, and are shown as `********` in **Show settings file**. The phone itself gets the real one over plain HTTP, like its SIP password: whoever has the phone's link can read both.
- Grandstream: if **Authenticate Conf File** is on in the phone, it refuses settings files without its admin password (P1); RaushPBX does not write P1, so keep that option off.

**PBX address**: RaushPBX uses its own address in the first phone network it is in (section 23). If that is the wrong one, or it has none there, set `RPBX_PBX_ADDRESS` in `.env` and restart.

**Softphone (Linphone)**: **Softphone** on the Phones page → choose the extension → **Make link and QR code**. In Linphone (on a mobile or computer on the phone LAN) choose *Fetch remote configuration* / *Scan QR code* and scan the code. The QR code holds a link, not the password; the link works **once**, for **15 minutes**, and stops when a newer link is made or the extension gets a new password. Other apps (Zoiper, MicroSIP and so on): enter the server, port 5060 UDP, the extension number as user name, and the SIP password from **Extensions** → **Password**.

**DHCP**: the links are per phone, so a DHCP option 66/160 cannot hand out one address for all phones; enter each phone's link on the phone. (Cisco 79xx phones are different: they only need the TFTP server's address, see below.)

### Cisco 79xx over TFTP

The older Cisco enterprise phones (7940/7960, 7941/7961, 7942/7962, 7945/7965, 7970/7975) fetch their settings only over TFTP. They must run **SIP firmware**; RaushPBX does not ship Cisco firmware.

1. **New phone**: brand **Cisco 79xx (SIP firmware, TFTP)**, the MAC address, the model (it decides the file format: 7940 and 7960 use `SIP<MAC>.cnf`, the others `SEP<MAC>.cnf.xml`) and the extension.
2. Point the phone at the PBX: either your DHCP server gives **option 150** (or 66) = the PBX's LAN address, or on the phone: **Settings → Network Configuration → IPv4 Configuration**, unlock with `**#`, set **Alternate TFTP** to *Yes* and **TFTP Server 1** to the PBX's LAN address. On a 7940 or 7960: **Settings → Unlock Config** with the password `cisco` (the default), then **Settings → Network Configuration**, set **Alternate TFTP** to *Yes* and **TFTP Server** to the PBX's LAN address.
3. **Set up** on the phone's row → **Open the phone's file (15 minutes)**, then restart the phone.

The file with the SIP password is available **only while it is open**: it closes as soon as all enabled extensions of the phone have registered on Asterisk, or after 15 minutes, whichever comes first (**Close now** closes it at once). Once a phone has fetched the file, only that address may fetch it again until it closes (a phone that moved: open the file again). When you press **Send settings to the phone**, the file opens in the same way, and only that phone gets a `syncinfo.xml` that makes it restart. Each open, fetch, refused request (with the reason, at most 30 a minute) and close is written to the audit log; refused requests are in the log of `rpbx_prov` too. TFTP has no secret link, so while the file is open anyone on the phone LAN who knows the MAC address could read it; that is why it opens only on request. Files without passwords are always available: `XMLDefault.cnf.xml`, `SIPDefault.cnf` (7940/7960), `dialplan.xml` and the firmware files.

**Firmware** (for example to move a phone from SCCP to SIP): get the files from Cisco, put them in `RPBX_DATA_DIR/tftp` on the server (readable by everyone, for example `sudo cp *.loads *.sb2 *.sbn *.bin /var/lib/raushpbx/tftp/ && sudo chmod 644 /var/lib/raushpbx/tftp/*`, with your data directory) and enter the load name (for example `SIP42.9-4-2SR3-1S`) in the phone's **Firmware load** field. The phone loads it at its next restart while its file is open.

**A phone from another PBX**: the file for a 7940/7960 also clears the outbound proxy and the other lines, because these phones keep old values until a file replaces them.

**SIP password length**: some older Cisco firmware refuses long SIP passwords. If the phone fetches its file but does not register, use **Set a 12-character password** in the Set up dialog (it gives the extension a new password; every other device on the extension needs it too).

**SIP port**: Cisco 79xx phones send from a random port but want answers on the port in their messages (5060). So for an extension whose phone is a Cisco 79xx, RaushPBX turns off `force_rport` and `rewrite_contact` (all other extensions keep them), and accepts their registration only with a Contact address in the phone networks; adding, removing or changing such a phone updates Asterisk by itself. Because of this, a **softphone on the same extension** (for example Linphone on a mobile) may not work properly, especially over Wi-Fi or behind a router: give the softphone its own extension.

TFTP (UDP 69) listens on the PBX's LAN address and answers only the phone networks; it only reads, never writes.

## 19. Update

```bash
cd raush-pbx
git fetch --tags origin
git checkout "$(git describe --tags --abbrev=0 origin/main)"   # the latest release
./deploy/gen-secrets.sh        # adds keys that new versions need
sudo ./deploy/prepare-host.sh  # adds data directories that new versions need
docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d
```

Version 0.9.0 needs nothing new; data and settings stay. Reports show waiting times and who answered in a queue only for calls after this update. Version 0.8.0 needs `sudo ./deploy/prepare-host.sh` once, for the directories of backups and certificates. All data and settings stay. HTTPS (section 25), the host service (section 24) and the firewall (section 22) stay off until you turn them on. Version 0.7.1 adds TFTP for Cisco 79xx phones (UDP 69 on the LAN, in `rpbx_prov`) and the folder `RPBX_DATA_DIR/tftp` for their firmware; run `sudo ./deploy/prepare-host.sh` once (or the update creates the folder itself). Version 0.7 adds the container `rpbx_prov` (phone provisioning, port 8485 on the LAN); nothing else to do. Version 0.6 needs `sudo ./deploy/prepare-host.sh` once: it gives the voicemail directory the rights the API needs to play and delete messages. Version 0.5 needs nothing new: the update builds the new Asterisk image with queues and music on hold. Version 0.4 needs two new data directories for sounds (`asterisk/sounds`, `asterisk/recordings`); `prepare-host.sh` makes them. Version 0.3 needs `RPBX_CDR_DB_PASSWORD` (call records); `gen-secrets.sh` adds it. From 0.3 on, the database asks for a password also from programs on the server itself (`deploy/postgres/pg_hba.conf`).

**Signed updates with automatic rollback.** With the host service (section 24) an installation without a Git checkout can update itself. The folder with `.env` and `deploy/` must be in a place that only root can change, for example `/opt/raushpbx`, and `docker` and `minisign` must be installed.

A new installation of this kind takes the files from the release instead of Git; then go on with `cp .env.example .env` in section 2 (all commands with `sudo`), and install the host service at the end:

```bash
sudo mkdir -p /opt/raushpbx && cd /opt/raushpbx
curl -fL https://github.com/gid0ra/RaushPBX/releases/latest/download/deploy.tar.gz | sudo tar xz
# ... section 2 from "cp .env.example .env" on, then:
sudo deploy/hostd/install.sh
```

**System** → **Update** then shows a new release and its notes, and the dashboard says so. The server looks for one once a day **only if you agree**: the setup wizard asks, and the page **Update** turns it on or off. For this it connects to GitHub, which sees the address of the server; no data of the phone system is sent. Installations from before v0.9.0 are off until an admin decides. While it is off, or where updates from the panel do not work, the panel reminds you to look for security updates by hand (**Check now**, or the [releases](https://github.com/gid0ra/RaushPBX/releases)). Nothing installs by itself. **Install** warns when calls are active. The page follows the update while the panel restarts, and shows the reason if the version before came back.

The same on the server:

```bash
sudo python3 -I /usr/local/lib/rpbx/rpbx_update.py check           # is there a new release?
sudo python3 -I /usr/local/lib/rpbx/rpbx_update.py install 0.9.0
journalctl -u rpbx-update                                          # what it did
```

1. The release is downloaded and checked completely first: its signature, the deploy files and every image. Until then nothing stops.
2. The panel stops, the database is copied and the new containers start. Asterisk restarts too, so calls in progress end.
3. For up to five minutes the updater checks that all containers are healthy, the API answers, Asterisk knows every extension, and the trunks that were registered are registered again.
4. If something is wrong, the files, the database and the containers from before come back by themselves. Call records of these few minutes can be lost.

After a power cut during an update, the next start finishes it or goes back. At least 3 GB plus twice the size of the database must be free on the disk. An installation with Git is updated as above.

## 20. Backup and restore

A backup is one encrypted file: all settings, users, extensions with their SIP passwords, call records, sounds, voicemail, Cisco firmware and the panel's certificates. After an update from v0.7 run `sudo deploy/prepare-host.sh` once; it makes the backup directory.

**In the panel** (**System** → **Backups**, admins only):

1. Under **Pass phrase and schedule** enter a pass phrase (at least 12 characters) twice. If you want, turn on **Make backups automatically** and choose the day and time. The time is in the time zone of the phone system. Press **Save**.
2. **Make a backup now** makes one at once. **Download** it and keep it in another place.

The last seven backups are kept; an older one is removed only after a new one was made and read back successfully. A backup that was missed because the server was off is made at the next start. A backup stops before less than 1 GB is free on the disk, so that calls and voicemail go on. If the last backup failed, the card says why.

**Recordings of calls** are not in the backups at first. **Recordings of calls too** puts them in; the panel shows how much larger that makes each backup. Mind the space: seven backups are kept here and on the other machine, and a backup for which there is no room fails as a whole. A restore of a backup without recordings leaves the recordings on this server alone; on a new server the calls are then listed without audio.

The pass phrase is stored encrypted on the server, because the schedule needs it. The panel never shows it. After a change, older backups still need the old pass phrase.

**Copy to another machine.** Under **Copy to another machine** choose SFTP (any SSH server) or SMB (a Windows share or a NAS), enter host, folder, user name and password, and press **Test and save**. The folder must exist; give every phone system its own one, and a user that can write only there.

- With SFTP the panel shows the server's key at the first connection. Compare it with the key on the server itself before you accept it. If the server shows another key later, nothing is copied until you have confirmed it.
- Every backup made by the panel is copied, read back and compared (size and SHA-256). The last seven copies are kept there; other files are never touched.
- The copy is the same encrypted file. The password of the target is stored encrypted and is never shown.
- If a backup or a copy failed, or the last good backup is older than the schedule says, the dashboard and the card warn until it is solved. A failed copy is tried again every hour.

**On the command line:**

```bash
docker exec -it rpbx_api rpbx-admin backup
```

The command asks for a pass phrase (at least 12 characters) and writes `raushpbx-<date>-<time>.tar.gz.age` into `RPBX_DATA_DIR/backups`. Copy the file to another place.

For a script, for example before an update, use the pass phrase that is saved in the panel:

```bash
docker exec rpbx_api rpbx-admin backup --saved-passphrase
```

It asks nothing and never shows the pass phrase. It does the same as the panel's button: the result is in the panel, the last seven backups are kept and the copy to another machine is made. The exit code is 0 only when the backup was made and read back; on any other code, stop. A failed copy does not change the exit code; the panel warns about it.

> **Without the pass phrase nobody can open a backup, you neither.** Keep it somewhere other than on this server.

**Restore in the panel.** In the card **Backups** press **Restore** next to a backup and enter the pass phrase of that backup. A file from another place comes in with **Bring in a backup file** first. Before anything changes, the panel makes a backup of the present state; without it there is no restore. At the end everybody is signed out: sign in with a user from the backup.

**On a new server** choose **Restore from a backup** in the setup wizard, after the setup code. Users and passwords then come from the backup.

**Restore on the command line**, on the same server or on a newly installed one: put the file into `RPBX_DATA_DIR/backups` and run:

```bash
sudo chown 2001:2001 /var/lib/raushpbx/backups/raushpbx-20270101-030000.tar.gz.age   # with your data directory
docker exec -it rpbx_api rpbx-admin restore raushpbx-20270101-030000.tar.gz.age
```

- A restore **replaces everything** on this server and signs everybody out. Outside calls and phones work again after a few seconds, when the API has started again.
- The file is checked completely before anything changes. A wrong pass phrase, a damaged file or a backup from a newer version changes nothing. A backup from an older version is brought up to date.
- `.env` is not in the backup and is not changed: every server keeps its own internal passwords.
- The phone networks, the panel management networks (section 23) and the public address stay the ones of this server, so that a restore does not lock you out. Only a new server takes the public address and also the phone networks from the backup.
- A backup without an active admin is refused. If a restore fails or the power goes off, the state from before comes back, at the latest at the next start.
- The file has the open [age](https://age-encryption.org) format: `age -d file.tar.gz.age | tar xz` opens it without RaushPBX.

## 21. Troubleshooting

| Problem | What to check |
|---|---|
| Panel does not open | Is the SSH tunnel window still open? `docker ps --filter name=rpbx_web` shows "Up"? Port 8480 on your computer already in use: use `-L 18480:127.0.0.1:8480` and open `http://127.0.0.1:18480`. |
| "Wrong username or password" | Check the user with `rpbx-admin list-users`; set a new password with `set-password`. |
| "Too many failed attempts" | Wait 15 minutes or run `set-password`. |
| Phone does not register | Is the phone in one of the phone networks (section 23)? Is the extension enabled? Number and password exactly as in the panel? Run `docker exec rpbx_asterisk asterisk -rx "pjsip show endpoints"`. |
| Dashboard says Asterisk is not reachable | `docker ps --filter name=rpbx_asterisk`; `docker logs --tail 50 rpbx_asterisk`. |
| A change in the panel does not reach the phones | **System** → **Status** → **Apply configuration now**, or `docker exec rpbx_api rpbx-admin apply-asterisk`; then `docker logs --tail 50 rpbx_api`. |
| Trunk stays "Rejected by the provider" | Username and password exactly as the provider gave them? Some providers need the *Authentication username* or *From user* under Advanced settings. `docker exec rpbx_asterisk asterisk -rx "pjsip show registrations"` |
| Trunk stays "Not registered" | Can the server reach the provider? Address and port right? `docker logs --tail 50 rpbx_asterisk` |
| Outside call says the number cannot be dialed | The extension's call permission does not allow that number, or no outbound route matches it. The Asterisk log shows `RaushPBX call denied`. |
| Outside call says all lines are busy | A concurrent-call limit is reached, or every trunk of the route is down. |
| Calls connect without audio | The provider cannot reach the RTP ports; behind a router see *Behind a router (NAT)* in section 8. |
| Calls are missing from Call records | `docker exec rpbx_asterisk asterisk -rx "cdr show pgsql status"` should say *Connected*. Restarting the API reconnects Asterisk: `docker restart rpbx_api`. |
| A sound file is refused | WAV, MP3, OGG, M4A or FLAC, at most 10 MB and 5 minutes. "The file could not be read as audio": try another format, or record it by phone. |
| `*77` says the number cannot be dialed | Recording is not open for this extension, or the 10 minutes are over: **Sounds** → **Record by phone** again. |
| A voice menu does not react to keys | The phone or provider must send keys as RFC 4733 (RTP events), the usual default. The Asterisk log shows `RaushPBX menu <number>` when a call enters a menu. |
| Calls to a queue go to the fallback at once | No member can take calls: are the members' phones registered (dashboard)? `docker exec rpbx_asterisk asterisk -rx "queue show"` shows each member's state. |
| A ring group goes to the fallback at once | No member is enabled or registered, or each phone refused the call. The Asterisk log shows `RaushPBX ring group <number>`. |
| Calls do not go to voicemail | Is **Voicemail** on for the extension? `docker exec rpbx_asterisk asterisk -rx "voicemail show users"` lists the mailboxes. |
| `*97` only beeps | This phone's extension has no voicemail. |
| The voicemail page says storage cannot be reached | Run `sudo ./deploy/prepare-host.sh` once and restart: `docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d`. |
| An inbound call goes to the wrong place at some hours | Check the **Time zone** and the ranges on the **Office hours** page; the list shows whether they are open now. |
| A phone does not fetch its settings | Is the phone in one of the phone networks and is the link typed exactly? `docker ps --filter name=rpbx_prov` shows "Up"? The audit log shows `phone.provision_refused` when the phone's MAC differs from the list. A blocked address (429) is free again after 10 minutes. |
| A Cisco 79xx phone does not get its file | Is the file open (**Set up**)? Does the phone use the PBX as TFTP server (option 150 or Alternate TFTP)? The audit log shows `phone.provision_refused` with `closed` when it asked while the file was closed. `docker logs rpbx_prov` shows each TFTP transfer. If it says "TFTP not started", another program on the server uses UDP 69. |
| `rpbx_prov` stops at start | It found no address of its own in the phone networks: set `RPBX_PBX_ADDRESS` in `.env`. |
| Logs | `docker logs -f rpbx_api`, `docker logs -f rpbx_asterisk`, `docker logs -f rpbx_web`, `docker logs -f rpbx_prov` |
| Asterisk console | `docker exec -it rpbx_asterisk asterisk -rvvv` |

## 22. Host firewall

On a new installation `prepare-host.sh` turns the firewall on (without it: `prepare-host.sh --no-firewall`). An installation that is there already is never changed by an update. There are two kinds of rules, both in an nftables table of their own (`inet rpbx`):

| | For | What stays open |
|---|---|---|
| `--default-drop` | a server that only runs RaushPBX | phone networks: SIP, voice, phone provisioning, TFTP. Trunk providers: SIP and voice. Management networks: panel (80, 443) and SSH. Everything else is closed, also all of IPv6. Ping is answered. |
| without it | a server with other services | the same limits for the PBX's own ports; all other ports are left alone |

```bash
sudo deploy/firewall/install.sh --default-drop
sudo deploy/firewall/install.sh 192.168.1.0/24              # a server with other services
# Some providers send audio from other servers than their SIP address; then add:
#   --rtp-from-anywhere
```

`--default-drop` first lists the ports that are open now, and is on for 60 seconds. Open the panel and a **new** SSH connection in this time and type `yes`; otherwise the rules from before come back by themselves, also after a restart. The panel itself must be opened to the network separately (section 25).

The networks (section 23) and the providers' addresses come from the panel: within seconds with the host service (section 24), otherwise every 5 minutes. A new list of management networks that you do not confirm in the panel is closed again after 60 seconds, too. Ports that Docker publishes for other containers are not covered.

Locked out? At the console: `sudo systemctl stop rpbx-firewall`. To remove it for good: `sudo systemctl disable --now rpbx-firewall rpbx-firewall-providers.timer rpbx-firewall-providers.path`.

## 23. Networks: phones and panel

**System** → **Networks** has two lists, one IPv4 subnet per line:

- **Phone networks**: phones register, talk and fetch their settings only from here (SIP access list, provisioning and TFTP). A phone in any other network is refused.
- **Panel management networks**: the panel answers only to addresses from here.

Until you save a list, both are `RPBX_LAN_CIDR` from `.env`. After that the saved list counts and `RPBX_LAN_CIDR` no longer does.

So that you do not lock yourself out:

- A list can never be empty, and a management list without your own current address is refused.
- Any other management change is tried for 60 seconds. Press **Keep the change** in that time; otherwise it goes back by itself, even if the server restarts meanwhile.
- The server itself and an SSH tunnel to `127.0.0.1` always get in.

If you are locked out anyway, set the networks on the server; this counts at once:

```bash
docker exec rpbx_api rpbx-admin list-networks management
docker exec rpbx_api rpbx-admin set-networks management 192.168.1.0/24 10.20.0.0/16
```

`phone` instead of `management` does the same for the phone networks. Subnets in one list must not overlap, the largest is `/8`, and IPv6 is not supported.

The panel itself still listens only on `127.0.0.1` in this version, so the management list has no effect on access through the tunnel.

## 24. Host service (optional)

The panel runs in a container and cannot reach the server itself. The small service `rpbx-hostd` does the few things that need the server. It knows a fixed list of commands, checks every value, and accepts only the panel. For now it shows the server's details under **System** → **Server**; it also passes on the wish for an update. The update itself is done by a second service, `rpbx-update` (section 19), which the same script installs when `docker` and `minisign` are there.

```bash
sudo deploy/hostd/install.sh             # install, or update after a new version
sudo deploy/hostd/install.sh --remove
journalctl -u rpbx-hostd                 # what it did, and for which panel user
```

Without the service the panel works as before and says that these functions are not available. Only admins can use them, and every command is written to the audit log.

## 25. Panel over HTTPS on your network

By default the panel is reached only through an SSH tunnel. To open it at `https://<server address>` for the management networks (section 23), set this in `.env`:

```bash
RPBX_PANEL_HTTPS=on
```

Then prepare the directories once and start again:

```bash
sudo deploy/prepare-host.sh
docker compose -p rpbx -f deploy/docker-compose.yml --env-file .env up -d
```

- Port 443 serves the panel, only to the management networks; other addresses get "403". Port 80 only redirects to 443. Both must be free on the server. Phones still fetch their settings over HTTP on port 8485.
- The server makes its own certificate, for its host name and its addresses in the phone and management networks, and renews it by itself. It is signed by an authority (CA) that exists only on this server and can sign for nothing but this name and these addresses.
- Your browser does not know this CA and warns. To get rid of the warning, open **System → Certificate of the panel** and press **Download the CA certificate**, then add the file to the trusted root certificates of your computer. For the first time do this through the SSH tunnel, or compare the CA's fingerprint on the page with `openssl x509 -in RPBX_DATA_DIR/tls/ca/ca.pem -noout -fingerprint -sha256` on the server.
- The SSH tunnel to `http://127.0.0.1:8480` keeps working. With `RPBX_PANEL_HTTPS=off` ports 443 and 80 are closed again.

**When the server's address or name changes**

- Before the first admin exists, the server makes a new CA and certificate by itself.
- Later the CA stays, because your computers already trust it, and the panel keeps working without a warning by the old name and by the addresses that did not change. The new address or name needs a new CA: the dashboard and the System page say so. Press **Make a new CA**, download it and add it to your computers again. The old CA's key is overwritten and the old CA can be removed from your computers.

**Your own certificate**

Under **Use your own certificate** paste a certificate (with its chain) and its key, both in PEM format, the key without a pass phrase. The server never replaces it; it only warns when it expires within 30 days or does not contain the server's address. **Use the server's own certificate again** goes back.

## 26. Licenses and credits

- RaushPBX is free software under the AGPL-3.0-or-later. **About RaushPBX** in the user menu leads to the source code of exactly the installed version (also on the sign-in page) and to the license texts of the panel's libraries and font.
- Everything else that RaushPBX uses is listed in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
- Persian prompts are spoken by a computer voice, no person recorded them:

| Voice | Model | Data it was trained on |
|---|---|---|
| Man | [ganji](https://huggingface.co/rhasspy/piper-voices/tree/b35e8d70c72a6e090b48d2886a80bce91d8a9593/fa/fa_IR/ganji/medium), Piper voices (rhasspy), revision `b35e8d70`, MIT | tts.datacula.com, CC0 by the model card only: the site is gone, so this is not confirmed |
| Woman | [Persian VITS TTS](https://huggingface.co/alifthi/persian-TTS/tree/6187d7638c4f22ec8b1ab79a07f7f369ffd94661), speaker `mana`, created by **Ali Fathi** (<https://github.com/alifthi>), revision `6187d763`, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), converted to 8 kHz | Mana-TTS and GPTInformal-Persian (CC0), FLEURS and LibriTTS-R (CC BY 4.0), Persian-Speech-Dataset (MIT) |

If you pass the woman's prompts on, keep the credit to Ali Fathi. Links and versions of the data are in THIRD_PARTY_NOTICES.md.
