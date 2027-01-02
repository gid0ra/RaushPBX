# RaushPBX architecture

**English** · [فارسی](architecture.fa.md)

State of version **v0.9.0**.

## Containers

All containers belong to the Compose project `rpbx` and use host networking. Everything except SIP, RTP and phone provisioning (8485, LAN address only) listens on `127.0.0.1`.

```text
 phones (LAN) ── SIP 5060/udp, RTP 10000-10999/udp ──► rpbx_asterisk
 phones (LAN) ── HTTP 8485 / TFTP 69 (settings files) ──► rpbx_prov ──► rpbx_db, rpbx_redis
                                                          ▲   ▲
 browser ── SSH tunnel ──► rpbx_web (nginx, 127.0.0.1:8480)    │   │ ARI 8482 (reload, info)
                             │ /api                       │   │ AMI 8483 (status, voicemail)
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
| `rpbx_asterisk` | Asterisk 24.0.0 built from source. PJSIP on UDP 5060, RTP 10000–10999, ACL limited to the phone networks and the trunk providers. Writes call records to `rpbx_db`. ARI on 8482 and AMI on 8483, both loopback only |
| `rpbx_api` | REST API under `/api` (OpenAPI at `/api/docs`). Users, sessions, extensions, CSV, Asterisk configuration, status. `rpbx-admin` CLI |
| `rpbx_prov` | Phone provisioning: plain HTTP on the PBX's LAN address, port 8485, settings files for desk phones and one-time softphone setup files; TFTP (UDP 69) for Cisco 79xx phones; LAN only, audited |
| `rpbx_db` | PostgreSQL: users, extensions (SIP passwords encrypted), trunks (passwords encrypted), routes, sounds, voice menus, office hours, ring groups, queues, voicemail PINs (encrypted), phones (provisioning tokens encrypted), call settings, call records, audit log. A password is required for every TCP connection, also from loopback (`deploy/postgres/pg_hba.conf`) |
| `rpbx_redis` | Sessions, login rate limits, locks, short status cache |
| `rpbx_web` | Unprivileged nginx serving the React panel, proxying `/api` to `rpbx_api`; strict CSP and security headers. With `RPBX_PANEL_HTTPS=on` also 443 (panel) and 80 (redirect) on all addresses |

## Configuration of Asterisk

- Static files in `asterisk/config/` are part of the image. Files with secrets (`pjsip.conf`, `ari.conf`, `manager.conf`) are rendered from `*.tmpl` at container start with `envsubst` and an explicit variable list, so dialplan `${...}` stays untouched.
- Extensions, trunks, routes and call settings live in the database. On every change `rpbx_api`:
  1. renders `pjsip_rpbx.conf`, `extensions_rpbx.conf`, `queues_rpbx.conf`, `voicemail_rpbx.conf`, `say_rpbx.conf` and `musiconhold_rpbx.conf` from Jinja2 templates (all values validated again),
  2. writes them atomically to the generated directory (mode 0640, previous version kept as `.bak`, an `.unverified` marker until verified),
  3. reloads `app_playback.so` (rules for numbers), `app_voicemail.so`, `res_musiconhold.so`, `res_pjsip.so`, `res_pjsip_outbound_registration.so`, `app_queue.so` and `pbx_config.so` through ARI,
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
                └──► nothing matches: [rpbx-wrong-number], a message, then 404

 provider ──► [from-trunk] (only trunk endpoints, matched by provider address)
                └──► number called (request URI, or To header) ──► [rpbx-inbound] route
                                     ├─ office hours? [rpbx-hours-<id>] ── closed ──► closed destination
                                     └─ destination: extension, voice menu [rpbx-ivr-<number>],
                                        ring group [rpbx-group-<number>], queue [rpbx-queue-<number>],
                                        voicemail [rpbx-voicemail] or hang up
                                     no route ──► default destination (extension 1001 at first)

 [rpbx-ivr-<number>]: Answer, Background(greeting), WaitExten
       key ──► any destination or repeat;  no valid key after the tries ──► fallback

 [rpbx-group-<number>]: Dial(all members, ring time)  or  Dial(member 1) ─► Dial(member 2) ─► …
       nobody answered ──► fallback
 [rpbx-queue-<number>]: Answer, Queue(rpbx-<number>, longest wait)
       TIMEOUT, FULL, JOINEMPTY, LEAVEEMPTY, JOINUNAVAIL, LEAVEUNAVAIL ──► fallback
```

- Trunks: a registration trunk has an outbound registration whose auth section name includes a hash of the credentials, so a changed password re-registers on reload. The provider's IPv4 address (resolved for host names) is added to the SIP ACL.
- Phones transfer into `[rpbx-transfer]`, which only has extensions, so a transfer cannot reach an outside number around the permission.
- **Who may call an extension** (`rpbx.callers`): the rule is JSON in `extensions.callers` (null = everybody). Without any rule the dialplan is the same as before. With one, `[rpbx-caller]` finds who is calling from the name of the PJSIP channel, never from the caller ID: an extension, `outside` (a trunk) or `unknown`, which is never allowed. After a blind transfer (`BLINDTRANSFER`) it is the phone that transferred; that is noted in `RPBX_BY` and forgotten when the caller chooses something in a menu. `[rpbx-callers-<number>]` has one line for each allowed caller, with the members of its ring groups; `DIALPLAN_EXISTS` asks it. Others go to `[rpbx-not-allowed]`, once per call (`__RPBX_OTHER`). Asterisk needs no API for this. The API keeps such an extension out of queues, and the apply step leaves it out again if both were saved at the same moment. New members of a ring group that a rule names need `extensions.manage` too.
- Trunk status comes from AMI: `PJSIPShowRegistrationsOutbound` for registration trunks, the qualify result for IP trunks.
- `tests/trunksim` is a second, small Asterisk used as a test provider by the smoke test and on the dev server (Compose profile `test`).

## Sounds, voice menus and office hours

- **Sounds**: `rpbx_api` converts every upload with `ffmpeg` (input formats limited, length and size checked, a time limit on the converter) to 8 kHz and 16 kHz WAV and writes them to `RPBX_DATA_DIR/asterisk/sounds` as `sound-<id>.wav` and `.wav16`. Asterisk mounts that directory read-only and plays `rpbx/sound-<id>`. Files are replaced atomically, and a version number in the API makes browsers fetch the new audio.
- **Hold music**: the tracks of the library are converted like sounds, but only to 8 kHz, and brought to one loudness 4 dB below the system voice. They are `RPBX_DATA_DIR/asterisk/sounds/music/<random name>.wav`, at most 100 MB together. Each music is a class `rpbx-music-<id>` (`mode = playlist`) in `musiconhold_rpbx.conf`. A queue names it as `musicclass`; calls on hold get it through `moh_suggest` of every extension and trunk. A caller who is waiting keeps the class the call began with. So a file is never replaced, and the file of a removed track is deleted only after a day. For shuffle the API writes the tracks in a mixed order, with `sort = randstart`: the random order of Asterisk plays the same track several times in a row. If all files of a music are missing, its queues play the class `default`.
- **Ready-made hold music** (`rpbx.ready_music`): `backend/music/music.json` names the music, the audio comes into the API image at build time (`backend/music/README.md`). Each has a row in `music` with its id in `ready`; without its audio it is not offered. The API copies the files to `RPBX_DATA_DIR/asterisk/sounds/.ready-music`, so a change of them needs no restart of Asterisk. Backups leave hidden folders out, and a restore does not touch them. The build converts three rounds of a track and keeps the middle one, so the end fits the beginning. It adds 22 samples of the next round, because Asterisk 24.0 does not play the last 44 bytes of a WAV file. The setup wizard writes the handpan into `music.hold` and `music.new_queue`; an update sets neither.
- **Recording by phone**: an admin arms recording for one sound and one extension for 10 minutes. The generated dialplan then has `*77` for that extension only, with a one-time token. Asterisk records into `asterisk/recordings` (group-writable); a kept recording is renamed `.ok.wav`, and `rpbx_api` picks it up within seconds, converts it like an upload and deletes the file.
- **Voice menus** are rendered as `[rpbx-ivr-<number>]` contexts; `[rpbx-menus]` lets phones dial them and is included in `[internal]` and `[rpbx-transfer]`. `RPBX_IVR_TRIES` counts plays without a valid key; `RPBX_IVR_STEPS` stops a call after 20 menus. Direct dial includes `[rpbx-extensions]`, so it reaches extensions only.
- **Destinations** share one shape everywhere: `{type: extension | menu | group | queue | voicemail | hangup | repeat, target}`. The API refuses unknown targets and refuses to delete an extension, a menu, a sound or office hours that something still uses. A destination that is disabled when the config is rendered becomes hang up.
- **Office hours** are rendered as `[rpbx-hours-<id>]`, a Gosub that returns `open` or `closed`. Holidays are compared with `STRFTIME(${EPOCH},<tz>,%Y%m%d)`, and ranges use `GotoIfTime` with the time zone. `GotoIfTime` includes the end minute, so `08:00–16:00` is written as `08:00-15:59`. The time zone is the call setting `calls.timezone` (default `Asia/Tehran`).

## Ring groups and queues

- **Ring groups** (2100–2199) are rendered as `[rpbx-group-<number>]`: one `Dial` with all enabled members (`ringall`), or one `Dial` per member in order (`hunt`). After each `Dial` the dialplan checks `DIALSTATUS` for `ANSWER`; otherwise the call goes to the fallback.
- **Queues** (2200–2299) use Asterisk `app_queue`. `queues_rpbx.conf` has one section `[rpbx-<number>]` per queue with static members `PJSIP/<extension>`, the strategy, ring time (`timeout`), `wrapuptime`, `maxlen`, `ringinuse = no`, and `joinempty` and `leavewhenempty` set to `paused,unavailable,invalid,unknown`, so a caller never waits for a queue that nobody can answer. The static `queues.conf` includes it, and the static `musiconhold.conf` defines the class `default` with the music files of the image.
- **Survey** (`rpbx.survey`, off at first): `Queue()` gets option `c`, so the caller goes on in the dialplan when the member has hung up (`QUEUESTATUS` is `CONTINUE`). `[rpbx-survey-possible]` runs on the phone that picks up and notes its extension on the caller's channel, only for callers from a trunk. `[rpbx-survey]` plays only if the caller was still connected to that extension, so not after an attended transfer. Its contexts are always rendered: callers who are in a survey while it is switched off finish it.
- Both are dialled from phones and transfers through `[rpbx-menus]`, count against the 20 menus per call, and add their number to the call's menu path.
- Live queue status comes from AMI `QueueStatus` (`QueueParams`, `QueueMember`, `QueueEntry`), cached in Redis like the other status queries.
- Calls in progress come from AMI `CoreShowChannels` (`rpbx.live_calls`): the channels of a call share `Linkedid`, and the generated context of the caller's channel names the queue, ring group or menu.
- Processor and memory come from `/proc`, the disk from the file system with `RPBX_DATA_DIR` (`rpbx.server_state`). `rpbx_api` needs no extra rights, no Docker socket and no host service for this.

## Voicemail

- Asterisk `app_voicemail` with file storage in `RPBX_DATA_DIR/asterisk/spool/voicemail` (context `rpbx`, mailbox `<extension>@rpbx`, WAV). The static `voicemail.conf` holds the general settings and includes the generated `voicemail_rpbx.conf`, which lists the extensions with voicemail and their PINs.
- **Call waiting off** (`extensions.call_waiting`: `default`, `on`, `off`; the default is `calls.call_waiting` in `app_settings`): the PJSIP endpoint puts every channel of the extension into `GROUP(rpbx-ext)=<number>`. `Dial` and `Queue` run `[rpbx-one-call]` on the called channel before the phone rings (option `b`): under a `LOCK` for the extension it counts the group and hangs its own channel up when there is another one. The caller's channel is told through `SHARED(RPBX_ONE_CALL)` and goes the "busy" way: voicemail, or `[rpbx-busy]`.
- The extension's dialplan sends an unanswered call (`NOANSWER`, `BUSY`, `CHANUNAVAIL`, …) to `[rpbx-voicemail]`, which runs `VoiceMail(<n>@rpbx,u)` (or `b` for busy). The destination type `voicemail` goes to the same context. The call record gets `rpbx_result = voicemail`.
- `*97` (static `[rpbx-voicemail-main]`) opens `VoiceMailMain` only for the mailbox of the calling phone's own endpoint, so a phone cannot try another mailbox's PIN. The PJSIP endpoint has `mailboxes = <n>@rpbx` for the message light.
- PINs are 4–8 digits, encrypted in the database like SIP passwords, and trivial PINs are refused. A PIN changed on the phone goes through `externpasscheck`/`externpass` (`/usr/local/bin/rpbx-vm-pin`): the script checks the same rules and leaves the new PIN in a file in the recordings directory, which `rpbx_api` stores encrypted within seconds.
- `rpbx_api` mounts the spool read-write (group 2000; Asterisk runs with umask 007) and reads the message files directly to list and play them. Marking heard and deleting go through AMI `VoicemailMove` and `VoicemailRemove` (AMI write class `user`), so Asterisk keeps its message numbering and the message light right. Every listen and delete is written to the audit log.
- The time of a message is spoken in the time zone of the settings (`[zonemessages]` in the generated `voicemail_rpbx.conf`), not in the time zone of the container.
- Voices: a voice is a folder `RPBX_DATA_DIR/asterisk/sounds/voices/<voice>`, and the language code of a call is its path, `rpbx/voices/<voice>` (for example `rpbx/voices/fa_female`). So a new voice needs no change of the image and no restart, and a call in progress keeps its voice. If a file is missing, Asterisk cuts the code at each `_` from the right and at last takes English. How numbers and dates are spoken comes from the generated `say_rpbx.conf` (one section for each voice; `say.conf` cuts the code at the **first** `_`), loaded by `module reload app_playback.so`. Without this file the built-in English rules are used.
- Where voices come from (`rpbx.voices`): a package is `backend/voices/<id>/voice.json` (names, language, list of files, sample) with rules in `backend/voices/rules`; its audio is not in Git ([backend/voices/README.md](../backend/voices/README.md)). The image build puts both in `/usr/share/rpbx/voices`. A new package needs no change of the code. At each apply the API makes the folders of all installed voices **sentence by sentence**: a sentence comes completely from the chosen package, else completely from another one of the same language, else it stays English. All prompts that are put together from pieces (numbers, queue position, voicemail counts) count as one. So no sentence has two voices.
- The chosen voice is the setting `prompts.voice`; without it the prompts are English, so an update changes nothing by itself. It is the `language` of every extension and trunk. For the time in `Queue()` the call has `<voice>_queue`, whose rules say the position as an ordinal.
- AMI has the class `call` for one purpose: a queue announcement that a caller hears only once. When music on hold starts after it (event `MusicOnHoldStart`), the API changes the language code of that call with `Setvar`. ARI refuses this for a call that is not in a Stasis application.
- Deleting an extension deletes its mailbox directory; creating one deletes any leftover directory with that number first.

## Phones and provisioning

- Table `phones`: MAC (unique), vendor (`yealink`, `grandstream`, `cisco-mpp`, `generic`), model, extension of account 1 (optional), note, provisioning token (encrypted with `RPBX_SECRET_KEY`, plus its SHA-256 for lookup), last fetch time and address. An extension with a phone cannot be deleted.
- Table `phone_accounts`: phone, position, extension (unique, so an extension is on one phone only). `phones.extension` is a copy of account 1, kept by the model. `rpbx.phones.ACCOUNTS` holds how many accounts a model can have, only with a source from its maker (GXP1625 and 7940: 2); every other model has one. A client that sends only `extension` changes account 1 and leaves the others. `phones.prov_given_accounts` holds the accounts RaushPBX once gave the phone: one that is no longer used is written switched off, others are not mentioned (a 7940 file always clears unused lines).
- Web page password (`rpbx.web_password`): `phones.web_password_enc`, or the default in `app_settings` (`phones.web_password`, off without a row); both encrypted. `web_password_fetched` holds the set time of the password in the file fetched last, so the panel can say whether the phone fetched the current one. Without a password the settings file does not mention it.
- Settings files are rendered from Jinja2 templates in `backend/src/rpbx/phone_templates/` (XML ones autoescaped; a value with a line break is refused): extension, display name, SIP password, the PBX's LAN address and port 5060, voicemail `*97` with MWI, NTP server, the PBX time zone in each vendor's form (Yealink offset and zone name, Cisco `GMT+hh:mm`, Grandstream POSIX rule from tzdata), and the phone's own provisioning link so it keeps fetching from RaushPBX.
- `rpbx_prov` (same image as `rpbx_api`, command `rpbx-prov`, host network) listens only on the PBX's LAN address (`RPBX_PBX_ADDRESS`, or its address in the phone networks), port 8485, plain HTTP. `GET /p/<token>/<file>` gives one phone its own file only (`/p/<token>//<file>` too, for Grandstream phones that keep an older link ending in `/`); clients outside the phone networks get 403; a User-Agent naming another MAC is refused; everything else is 404 with no detail. Redis limits: 60 requests a minute per address; 20 unknown links in 10 minutes block the address for 10 minutes. No access log (paths hold tokens); every fetch is in the audit log, and every refusal with its reason and without the token, there and in the container log (the same one once a minute, at most 30 a minute).
- Settings a phone does not have yet: at each fetch `rpbx_prov` stores a keyed fingerprint (HMAC with a key derived from `RPBX_SECRET_KEY`) of what the file said about the account (extension, name, password, voicemail, PBX address) and the extension numbers (`phones.prov_fetched_mark`, `prov_fetched_extensions`). The API compares it with the present settings (`rpbx.phone_refresh`). Phones of an earlier version, and all phones after a restore with another key, get the present one at the first start, if they ever fetched: no false warning. After a fetch with another extension `rpbx_prov` ends this phone's old registration (User-Agent and address must fit): it moves the expiry of that one contact in Asterisk's database into the past, and Asterisk removes it itself. `POST /api/phones/{mac}/update` sends a SIP NOTIFY `check-sync` to the one registered address through AMI (`PJSIPNotify` with a URI, from the endpoint `rpbx-notify`, which nobody can use to come in). Only 7940/7960: they then ask for `syncinfo.xml`, which only the address that was told gets, and restart.

- Softphones: the API stores a one-time token in Redis for 15 minutes, bound to the extension row and a hash of its encrypted password (at most one per extension), and returns `http://<pbx>:8485/s/<token>/linphone.xml` as a QR code (`segno`). `rpbx_prov` takes the token with `GETDEL` and serves a Linphone remote provisioning XML.
- Plain HTTP on the LAN is a decision for v0.7: most desk phones cannot check a certificate of a local server. Keep phones on their own network where possible.
- Cisco 79xx phones (SIP firmware) fetch over TFTP: `rpbx_prov` also runs a small read-only TFTP server (`rpbx.tftp`, RFC 1350 with the blksize, tsize and timeout options) on the same address, UDP 69, answering only the phone networks, each transfer from its own UDP port. The container starts as root only to bind port 69 (capabilities `NET_BIND_SERVICE`, `SETUID`, `SETGID`, all others dropped, `no-new-privileges`) and then runs as the `rpbx` user. A phone's own file (`SEP<MAC>.cnf.xml`, or `SIP<MAC>.cnf` for 7940/7960) holds the SIP password and has no secret link, so it is served only while an admin has opened it (`POST /api/phones/{mac}/tftp`): the window lives in Redis for 15 minutes and `rpbx_prov` closes it as soon as all enabled extensions of the phone have registered (every 5 seconds it compares their PJSIP contacts through AMI with those noted when the window opened). Files without secrets (`XMLDefault.cnf.xml`, `SIPDefault.cnf`, `dialplan.xml`) are generated on request; firmware files are served as they are from `RPBX_DATA_DIR/tftp` (mounted read-only). After the first fetch only that address may fetch the file again (claimed atomically in Redis). Clients cannot ask for TFTP timeouts above 5 seconds or blocks below 512 bytes, every transfer has a total deadline (60 seconds, more for big files), firmware is cached in memory up to 192 MB in all; packets other than read and write requests on port 69, and requests over the limits, are dropped without a reply. Opens, fetches, refusals and closes are audited. In `pjsip_rpbx.conf` the endpoint of an extension whose phone is a Cisco 79xx uses the template `endpoint-fixed-port`: `force_rport = no`, `rewrite_contact = no`, and a Contact only in the phone networks (these phones send from a random port but want answers on the port in Via and Contact); the API regenerates the config when such a phone is added, removed, or changes brand or extension.

## Call records

- Asterisk's `cdr_pgsql` writes one record per party pair into the table `cdr`, as the role `rpbx_cdr`, which may only insert. Unanswered, busy, failed and refused calls are recorded too. Times are UTC.
- The dialplan adds `rpbx_direction`, `rpbx_from`, `rpbx_to`, `rpbx_extension`, `rpbx_trunk`, and `rpbx_result` for calls that went to voicemail (voicemail) and for calls RaushPBX refused itself (denied, limit, no-route, invalid, failed).
- `rpbx_ivr` holds the voice menu path: menus separated by `/`, each followed by the keys pressed there, for example `2000:1/2001:-` (`-` means no valid key, so the fallback was used). It is kept on the channel in `RPBX_IVR_PATH` and stops growing at about 200 characters.
- For calls to a ring group or queue the dialplan does not know which phone answers; the API then takes the extension from the called channel (`PJSIP/<extension>-…`).
- A call can have several records: one per trunk tried, or after a transfer. They share `linkedid`. The API shows one row per call: the record where a person talked longest, else the latest one. Its voice menu path comes from the record with the longest path.
- The result says whether a person picked up. Voice menus and queues answer the call themselves, and Asterisk writes `ANSWERED` also when the caller hangs up there; such a record has no called channel, and a phone that only rang gives `NO ANSWER`. `rpbx.call_records` works the result out from this when it reads, so older records are right too and stay as Asterisk wrote them. `service` is a call to the PBX itself (600, `*97`, `*77`); `unknown` is a call Asterisk answered without anything stored that says who took it. It does not count as answered.
- `rpbx_picked_up` is the time a person picked up an extension, set by `[rpbx-picked-up]` on the phone that answered (Dial option `U`, Queue gosub). Talk time counts from there. Records from before v0.9 do not have it: for calls through a menu or queue their talk time includes the waiting.
- `rpbx_hours` (`open` or `closed`) says for an inbound call through a route with office hours which way it went. An outside call that nobody took gets its result from the dial status in `rpbx_result` (`no-answer`, `busy`, `failed`); a failed one also has the provider's cause in `rpbx_cause` (Q.850: 1 = the number does not exist). Older records have neither.
- Every phone that rang has a record of its own, also those that did not pick up in a ring group or queue (`dstchannel`, not answered).
- What happens in the queues (entered, connected, gave up, with the seconds waited) goes into the table `queue_log` through `res_config_pgsql`, with the same role; the file `queue_log` is still written. Asterisk reads no configuration from the database. Its `callid` is the `uniqueid` of the caller's call record. `RPBXREFUSED` is our own event: the caller could not join (queue full, or no member available), which Asterisk itself does not note. `RPBXVOICEMAIL` is ours too, without a queue: a caller was in the mailbox of the extension in `agent`, and `data1` says whether a message was stored (`yes` or `no`, since v0.10). It is there and not in the call record, because that is closed as soon as the caller hangs up. Queue events follow the same retention.
- The survey writes two events of ours into `queue_log`: `RPBXSURVEYON` (the member in `agent` picked up a call that could have a survey) and `RPBXSURVEY` (`data1` is the score 1–5 or `none`, `data2` the seconds it took), written by a hangup handler, so also when the caller hangs up. They need no table of their own, and are kept and backed up with the other queue events. The time of the survey is a record of its own in `cdr` without a called channel, which counts as no talk time.
- `RPBXREDIRECTED` in `queue_log`, without a queue: the caller may not call the extension in `agent`; `data1` is where the call went instead (an extension, `voicemail` or `announcement`). Since v0.11.
- Scores in the reports (`rpbx.report_survey`, `/api/reports/survey`): `rpbx.queue_calls.surveys` gives one row per call and says whether it is in the base (`asked`), `transferred` or `off`; the filters `survey` and `score_id` of `/api/cdr` use the same query. Low scores that are taken care of are in `survey_follow_ups`, by the id of the event in `queue_log`; the clean-up of old calls deletes them too. The first mark wins (`ON CONFLICT DO NOTHING`); it needs `queues.manage`.
- Reports (`rpbx.reports`, `/api/reports/calls`) use the same rows as the call list, so both agree for the same period; days and hours are those of the PBX's time zone (the panel sends days, `first_day`/`last_day`, and gets the zone with `/api/auth/me`). Calls to the PBX itself are counted only as `service`. A call that rang at several extensions counts as missed for them only when nobody took it. Queue numbers come from `queue_log` and exist only from the day it is written. `rpbx.queue_calls` turns the queue log into one visit per call and queue; `calls_since`/`queues_since` tell the panel where "no data" ends. Every number of `/api/reports/calls`, `/reports/queues/{n}` and `/reports/extensions/{n}` has a filter of `/api/cdr` that lists the same calls (`lost`, `role`, `via`, `queue`, `queue_result`, `wait_from`, ...); `tests/test_report_details_integration.py` compares both. Excel files (`rpbx.excel`) hold text and numbers only, never formulas; their headings are in `rpbx/texts/{en,fa}.json`. A question about more than 93 days is a long one (`rpbx.report_slots`): one runs at a time (two from 16 processors), short ones have places of their own, the rest waits without a database connection. At most 20 wait and 6 belong to one user, then the answer is 503 `report.busy`; a request ends after 120 s, its Excel or CSV file included. Speed test with many calls: `RPBX_TEST_MANY_CALLS=500000 pytest tests/test_reports_speed.py`.
- `rpbx_api` sets the password of `rpbx_cdr` at start from `RPBX_CDR_DB_PASSWORD`. It sends a SCRAM verifier, never the password. It then unloads and loads `cdr_pgsql` through ARI, because the module reads the table's columns only when it connects at load time.
- The API deletes records older than the retention setting (`cdr.retention_days`, default 365) shortly after start, then daily.

## Recording of calls

- Asterisk starts and stops a recording itself, in the moment two channels are connected or parted; the API is not needed for that. The dialplan is generated (`[rpbx-rec-…]` in `extensions_rpbx.conf`); calls enter it only while the main switch is on or a rule can start a recording.
- Each channel is recorded alone with `MixMonitor`, and only what its own phone says (option `r`). So the voice of an extension with the rule **never** is in no file, whatever happens to the call.
- A call is looked at in pairs. `[rpbx-rec-pair]` decides for two channels that talk to each other and runs when a phone picks up and when a channel has left. An attended transfer runs no dialplan, but the phone that hands over leaves, and its hangup handler (set by the PJSIP endpoint) looks whom the other side talks to now. In the test this takes 20 to 50 ms.
- Rules: **never** wins over everything, then **always**, then **on request**, then the main switch. A queue has a rule too; it counts while the caller is in the queue and for the call that comes out of it.
- **On request** is the key code `*1` (`features.conf`), only for extensions with this rule.
- The API (`rpbx.call_recordings`) finishes a recording when no channel of the call is left: it takes the files into a folder only it can open (`calls/store`), puts all parts on one time line and compresses them with ffmpeg (Opus, 24 kbit/s for each channel and one mixed file), at the lowest priority in a process of its own. The original files are deleted only after the result was decoded again and the database knows it, so every step can be repeated after a power cut. A file that was cut off is kept and the recording is marked as incomplete.
- One call has one recording, also after transfers: parts belong together when they share a channel. Table `call_recordings`; the call list finds it by the ids of the channels.
- Rights: `recordings.listen`, `recordings.download` and `recordings.delete`, only for admins; each use is in the audit log. Recordings are deleted after the days of the setting, never later than the call records.
- A new file is begun only while `calls/on` is fresh (15 minutes). The API renews it when there is room on the disk; the call itself never depends on it.
- Limits: a conference made **inside** a phone is mixed by the phone, so its own side can carry the voice of a third person. What a caller says while on hold is recorded.

## Networks

Two settings in `app_settings`, each a list of IPv4 subnets (`rpbx.networks`): `network.phone_networks` and `network.management_networks`. While one is not stored, `RPBX_LAN_CIDR` stands in for it.

- Phone networks: written to `pjsip_rpbx.conf` as `local_net`, ACL `permit` and (Cisco 79xx) `contact_permit`; the base `pjsip.conf` allows only loopback. `rpbx_prov` reads them every 5 seconds for HTTP and TFTP, and starts again when its own address changes with them. The optional firewall reads them with `rpbx-admin list-networks phone`.
- Management networks: every API route except `/api/health` checks the client's address. Loopback always passes. The address comes from `X-Real-IP`, which counts only when the connection comes from loopback (nginx).
- A management change is stored as `network.management_pending` with an end time 60 seconds ahead and is in force until then; the confirmed list stays untouched. `POST /api/settings/networks/confirm` makes it the confirmed one. Without that the end time alone brings the old list back, also after a restart; a task in `rpbx_api` then removes the leftover and writes the audit entry.

## NAT

The public address set in the panel is appended to the UDP transport as `external_media_address` and `external_signaling_address`. `local_net` is the phone networks and loopback. A reload of `res_pjsip` applies both without a restart. The transport has `allow_reload = no` on purpose: with `yes`, every change saved in the panel would close the SIP socket and open a new one, and calls in progress would lose their answers and hangups.

## Security

- Panel passwords are hashed; sessions are random tokens in Redis, sent as an `HttpOnly`, `SameSite=Strict` cookie. Login attempts are limited per user and per address.
- Users (`/api/users`): a password made by the panel sets `users.must_change_password`; until the user has changed it, `current_user` refuses everything but that. Dangerous changes need a session whose password was given in the last 10 minutes, at the sign-in or with `POST /api/auth/confirm` (else 403 `auth.confirm_password`). A new password, disabling and deleting end the user's sessions.
- Roles: `admin` may do everything; `operator` is read-only and never sees secrets; both are fixed in `rpbx.permissions`. Other roles are rows in the table `roles` with a list of permissions. A permission is `<section>.view` or `.manage`; secrets, listening to voicemail and each part of the system settings have their own, and some (`ADMIN_ONLY`) cannot be given to a role. Every API route asks for a permission, never for a role (a test walks through all routes), and reads the role with each request. `rpbx.roles` keeps the rules: nobody gives more than they have or changes their own role, and the last active admin stays (also with two requests at once: a lock on the row of `admin`). `/api/names` gives pages the names of other sections without their settings. The panel gets its list with `/api/auth/me` and hides what the user cannot use.
- SIP passwords are encrypted with Fernet using `RPBX_SECRET_KEY`. Reveal, regenerate, export with passwords, logins and changes are written to the audit log.
- Every secret is in `.env` (git-ignored, mode 600), generated by `deploy/gen-secrets.sh`.
- PostgreSQL asks every TCP connection for a password, also from programs on the server itself: with host networking, loopback is shared with everything on the server. Asterisk's database role can only add call records.
- `rpbx_api` has no access to Docker or to the host. The optional host service `rpbx-hostd` (`deploy/hostd/`, systemd, not a container) listens on a Unix socket in `RPBX_DATA_DIR/hostd`, accepts only root and the API's user, and knows a fixed list of commands with checked arguments. The API writes an audit entry before each command.
- Updater (`deploy/update`, systemd service `rpbx-update`, root): `rpbx-hostd` only writes a request file; the updater trusts nothing in it but a version number. It takes new key lists from the `main` branch and from the release, checks the manifest's signature, the deploy files' hash and pulls every image by digest before anything stops. Each step (prepare, switch, check, commit or rollback) is written to `/var/lib/rpbx-update/job.json` first and can be repeated, so a power cut ends in the old or the new version, never between them. The database from before is kept under another name until the checks have passed.
- Host firewall (`deploy/firewall/`, nftables table `inet rpbx`): in new installations everything that comes in is dropped except what the phone networks, the management networks and the providers need. The host reads these lists from `rpbx_api` itself and checks them again; `rpbx-hostd` only says that they changed. A management list that is tried is in a set of its own whose entries expire in the kernel.
- Panel over HTTPS (`rpbx.tls`, off by default): `rpbx_api` makes a CA with critical name constraints (host name and own addresses) and the panel's certificate in `RPBX_DATA_DIR/tls`; `rpbx_web` sees only `tls/server`, never the CA's key, and loads a renewed certificate within seconds. nginx asks `GET /api/access` for every request on 443, so pages, too, are only for the management networks. The session cookie is `Secure` when the browser came over HTTPS. No HSTS, because the certificate is a local one.
- Backups (`rpbx.backup`): a tar inside [age](https://age-encryption.org) encryption with a pass phrase, in `RPBX_DATA_DIR/backups`. The database is stored as table data with its schema revision, not as SQL. A restore checks the whole file, fills a second database and then renames it into place together with the files; at every start `rpbx_api` finishes or undoes a switch that was interrupted and ends all sessions after a restore. Table data is never written to the disk unencrypted while a backup is made, and links in the voicemail directory (writable by Asterisk) are not followed. Stored secrets are encrypted again with the device's own `RPBX_SECRET_KEY`.

## Frontend

React, Vite, TypeScript, Tailwind CSS, TanStack Query, React Router, i18next. Translations are in `frontend/locales/{en,fa}.json` with language-neutral keys; Persian switches the page to right-to-left. An ESLint rule rejects UI text without a translation key, and a test checks that both languages have the same keys. Colours, spacing and font are variables in `frontend/src/index.css`, for the light and the dark theme; `look.test.ts` checks their contrast in pairs and refuses a fixed colour in a page. `menu.ts` holds the menu, `permissions.ts` what each page needs; pages of one menu entry are tabs with their own address. Tables with the class `stack` turn into blocks on a phone, with the title from `data-label`.

## Tests and CI

GitHub Actions on every pull request: shell and Compose checks, translation key parity, Ruff and pytest with real PostgreSQL and Redis, an Asterisk build with a smoke test (boot, dialplan, ARI and AMI on loopback, config reload), and frontend lint, tests and image build. `tests/e2e/run.sh ui` opens every page on a real server in both languages, both themes, desktop and phone, and checks translation, layout, console errors and the contrast of the text really shown. `tests/update/device.sh` updates a real 0.8.0 in the test lab.

## Not in v0.9.0

Voicemail by email, voice prompts in Persian, provisioning over HTTPS, Cisco firmware (the admin supplies it).
