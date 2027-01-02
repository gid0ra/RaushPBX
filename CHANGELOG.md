# Changelog

**English** · [فارسی](CHANGELOG.fa.md)

## v0.11.0 (in development)

### Added
- Roles of your own (**System** → **Roles**): for each section nothing, see or change. Passwords, listening to voicemail and each part of the system settings are rights of their own. The API checks every request, not only the panel. Admin and Operator stay as they are, and every user keeps their role. Recordings and restoring a backup stay with Admin.
- Every user can change their own password (**user menu** → **Change password**). Their other browsers are signed out at once. Passwords that are easy to guess are refused.
- **System** → **Users**: add, disable and delete users, give a role or a new password. The panel shows a new password once, and the user chooses their own at the first sign-in. Dangerous changes ask for your own password again. `rpbx-admin` works as before and is the way back in. Existing users and passwords stay as they are.
- **Who may call** an extension (**Extensions** → **Edit**): everyone, or only chosen extensions and ring groups. Everyone else goes to another extension, the voicemail or a message; calls from outside can have a place of their own. It holds for direct calls, transfers, voice menus, ring groups and inbound routes, and the caller is known by the phone, not by the number it shows. Such an extension cannot be a member of a queue. The call records show where a call was redirected from. **After the update every extension stays open to everyone.**

### Changed
- The last active admin can no longer be switched off or get another role, also not with `rpbx-admin`.

## v0.10.0 (in development)

### Added
- Calls can be recorded (**Recordings**, only for admins; off at first): all calls, or by a rule for each extension and queue (always, on request with `*1`, never). Each side is in its own file, a transferred call stays one recording, and every listen, download and deletion is audited. Recordings are compressed, deleted after a number of days and limited in size; a full disk never stops a call. Backups can hold the recordings too; this is off at first.
- Whether a caller really left a voicemail message is stored from now on, for a later report.
- The time of a voicemail message is spoken in the time zone of the settings (it was UTC).
- Language and voice of the phone prompts can be chosen, with a sample to listen to: in the first setup and in **System** → **Calls and phones**. Persian has a woman's and a man's voice. Numbers, queue positions, dates and times follow the grammar of the language. No restart; a call in progress keeps its voice, and no sentence has two voices. **Existing installations keep English until an admin chooses.**
- **System** → **Phone prompts** lists every sound the system plays, with the words to say. Each one can be replaced by a file of your own and set back to the version before or the default. The file is made as loud as the others and cut at both ends, and you hear it before callers do. Pieces of sentences, such as numbers, wait until all have your voice.
- A phone prompt can also be recorded with the microphone in the browser or on a phone (`*77`), and the recording sheet for a speaker can be downloaded.
- A complete voice of your own: add it on the same page and fill it with a ZIP file. The panel shows a report first and then uses all sounds in one step, or none.
- Call queues tell callers their place **never**, **always** or **only when all members are busy**. In the last one they first hear once that all are busy. Queues that announced the place before are set to **only when all members are busy**, which is what they did.
- An installation can have a name (user menu, browser tab, sign-in page), and a test installation shows a band on every page (`RPBX_TEST_INSTALLATION=on` in `.env`).
- A second call to an extension that is in a call can be switched off, for all extensions (**Call routes** → **Call settings**) and for each one. The caller gets the voicemail, or a sentence that the extension is in a call; ring groups ring only the free members. It works in the PBX, for every phone. It stays on after the update. The CSV file of extensions has a new optional column `call_waiting`.
- Callers can hear why a call did not work: the extension is in a call, does not answer or its phone is off, or all lines of a route are busy (**Call routes** → **Call settings**). Voicemail comes first, the call is not answered for it, and calls through a menu, group or queue stay as they are. On in new installations; **off after an update until an admin switches it on.** Two new sentences: `rpbx-offline` and `rpbx-no-answer`. The panel warns when the chosen voice does not have a message, and the call settings show changes that are not saved and ask before the page is left.
- **Hold music** of your own: upload tracks, play them in order or shuffled, and choose one for each queue and one for calls on hold. All tracks are made equally loud. No restart; a waiting caller keeps the old music. At most 100 MB together, part of every backup. **Nothing changes until an admin chooses music.**
- **Ready-made hold music**: Handpan, Saxophone and Harmonica. New installations begin with the Handpan; **an update changes nothing until an admin chooses.**
- Reports, tab **Trends**: the busiest hours of the week, the length of conversations, the answer rate of the last 8 weeks or 12 months, answers within the target per day, and a comparison of the queue members; for all calls or one queue. Every count leads to the list of its calls.
- The Excel file of a report has a sheet **Charts** with real charts, in Persian from right to left. They are made from the numbers in the same file, can be edited and change with them.
- A phone can get another extension without being set up again: its link stays, the list shows **Old settings** until the phone has fetched the new ones, and a panel beside the list shows the next step for the brand. Cisco 7940 and 7960 can be told from the panel to fetch their settings (never during a call). When a phone has fetched them, its registration with the old extension ends; other devices of that extension stay.
- **Survey after a call in a queue**: when the member hangs up first, a caller from outside can give a score from 1 to 5, which is shown with the call in the call records. It needs the main switch (**Call routes** → **Call settings**), the switch of the queue, and a voice with the three sentences. **Off until an admin switches it on.**
- **Customer satisfaction** in the reports (tab **Trends and satisfaction**): average score with the number of scores and the share of callers who took part, how many gave 5 to 1, 8 weeks or 12 months, scores by member, and the low scores to follow up, which an admin marks as done. For all queues or one, also in Excel. Every count leads to its calls.
- **Several extensions on one phone**: the Grandstream GXP1625 and the Cisco 7940 can have two, each on its own line and with its own number. The file of a Cisco 79xx phone stays open until all its extensions have registered. CSV files have a new, optional last column `more_extensions`; files of before still work.
- This update restarts Asterisk once.

### Changed
- The panel has a new look and a logo: cards on a quiet background, a narrow green menu with icons, and the theme button at the top of every page. All pages, addresses and rights stay as they were. A new browser starts in the light theme; who used the panel before keeps the theme.
- The dashboard shows more at a glance: today compared with yesterday, the kinds of calls, incoming and outgoing calls by hour, who is free in each queue, and the last calls. The numbers of the reports stand in cards of their own.
- The settings of an extension, queue, ring group, voice menu, office hours, trunk, call route and phone open beside the list instead of a window over it: two columns, switches, one short sentence for each option, and **Save** always in sight. The panel says when something is not saved and asks before changes are lost.

### Fixed
- Incoming calls of providers that send the account name as the number called, and the real number only in the To header, go to the destination of that number. They always went to the default destination.
- Saving a change in the panel no longer disturbs calls in progress. Until now a caller could miss that the other side answered or was busy, a phone could miss that the call had ended, and a phone that had just registered could be unreachable for up to a minute.
- In Persian, the title of an extension's panel shows number and name in the right order.
- Reports no longer get slow after a few uses. With many calls the summary could take 20 seconds from the sixth time on.
- A phone that dials a number that does not exist hears a message in the language of the phone prompts (it was only a busy tone), and the call is in the list as **Invalid number**. A call transferred to a wrong number is not lost: it stays with the phone that transfers, or comes back to it.

## v0.9.0 (in test, not released yet)

### Added
- `rpbx-admin backup --saved-passphrase` makes a backup with the pass phrase saved in the panel, without showing it; for scripts and before an update.
- The user menu, the last row of the side menu: appearance, language, **About RaushPBX** and sign out. About shows the version, the license, the guide and the source of exactly the installed version (also linked on the sign-in page).
- The license texts of the panel's libraries and font (link **Licenses**) and of Asterisk are in the images; `THIRD_PARTY_NOTICES.md` lists every part that is not ours.
- `deploy/up-from-source.sh` installs a build from source. If only the API or the panel changed, Asterisk keeps running. If Asterisk has to be replaced, nothing is installed until you ask for it (`--restart-asterisk`), and never during a call. The end-to-end test restarts the containers only when asked for by name.
- The password of a phone's own web page can be set from the panel (Yealink, Grandstream, Cisco multiplatform): one for each phone, typed or generated, and an optional default for all phones (off at first). It reaches the phone at its next provisioning; the panel shows whether the phone has fetched its file since the last change. Stored encrypted, admins only, audited.
- Sales manager's report (menu **Reports**): summary, each queue, each extension and the hours of the week, compared with the period before, with "No data" where nothing was stored. Waiting times, answers within a target time (20 seconds, can be changed), how each queue member did, where missed calls were lost and the results of outgoing calls. Every number leads to the list of the same calls. Excel, and print or PDF. The guide says what each number means.
- The call list: Excel download, and its filters are in the address of the page.
- System: the sections are tabs with their own address (status, update, network and certificate, backups, calls and phones), and the notes of the dashboard open the right one. Sign-in and first setup in the new look.
- Lists on a phone: each row is a block with the title beside each value, so the buttons are always on the screen.
- Fixed in Persian: the titles of the number pattern fields of an outbound route stood over the wrong fields; the arrow between trunks pointed the wrong way; office hours started the week on Sunday.
- Extensions: a panel beside the list with everything about the chosen extension: registered devices, desk phone, outside calls, voicemail, queues and ring groups, report and calls. Edit, password, voicemail PIN and delete are in this panel. Other pages link to it.
- Reports and call lists of a long period: the panel says "Calculating…", only a few long reports run at the same time and the others wait for their turn, so that pages, phones and calls are not slowed down. The call list refreshes by itself for up to 31 days only. Charts of more than 92 days show months.
- Reports on paper and as PDF: the title and the file name give the queue or extension, no scroll bars, a box or table that fits on a page is not cut, longer tables repeat their headings, and no empty last page. Bars are as long as the share beside them, less than a minute is shown in seconds, and a missing period before is said once at the top.
- Refused requests of phones: one address, or many refused addresses, can no longer hide the others from the event log.
- The end-to-end test measures the contrast of the text on every page, in both languages and themes. The hint text of empty fields was too faint and is darker now.
- The guide lists the phones that were tested with a real device.

### Changed
- **New license:** from this version on, RaushPBX is under the GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later). Earlier versions stay under the GPLv3. For an installation of your own nothing changes; whoever offers a changed version to others over a network must give them its source code.
- The server looks for a new version at GitHub only after an admin has agreed: the setup wizard asks, and **System** → **Update** changes it. **Existing installations: this is off after the update until an admin decides.** While it is off, the panel reminds to look for security updates by hand.
- New look, step 1: one set of colours, spacing and font (Vazirmatn in every language) for the light and the dark theme, defined in `frontend/src/index.css` only. A test checks the contrast of both themes and that no page uses a colour of its own.
- The API gives the panel the list of what the user may do (`/api/auth/me`, `permissions`), and asks for one of these permissions on every route. The menu, the pages and the buttons follow this list, not the name of the role. The two roles can do the same as before.
- The menu is at the side of the panel, in groups; on a phone or tablet it opens with a button. Pages that belong together (such as extensions and phones) share an entry and are switched with tabs. No page was removed and all addresses stay the same.
- Date fields are Shamsi when the panel is in Persian: type a date such as 1405/10/8 or choose it from a calendar. Lists already showed Shamsi dates.
- **Answered** in the call records now means that a person picked up. Callers who hang up in a voice menu or a queue are "No answer"; calls to the PBX itself (600, `*97`, `*77`) are "PBX service"; what cannot be told is "Unknown" and does not count as answered. This also corrects older calls, without changing their records.
- Queues: how long each caller waited, who answered and who gave up is stored from now on. Talk time of calls through a menu or queue no longer includes the waiting.
- Also stored from now on, for the reports: whether an inbound call came in open or closed hours, why an outside call failed (as the provider said), and callers a queue could not take. An outside call that was busy or not answered is no longer shown as "Failed" after a first line that did not work.
- New dashboard: calls in progress, callers waiting, calls of today by hour, missed calls, a list of what needs attention, and the use of the processor, memory and data disk (a warning above 80 %, a serious one above 90 %).
- API: totals of a period per day, busy hours, extension and queue (`/api/reports/calls`), and Excel files of these totals and of the call list, in English or Persian, with Shamsi and Gregorian dates. The CSV file stays.
- Phones page in Persian: the extension number and its name, and the time and the address of the last fetch, no longer stick together.
- Every time in the panel, the day filter of the call list and the CSV file are in the time zone of the PBX, not of the browser. Its name is shown below the filters.
- Calls to the PBX itself (600, `*97`, `*77`) are no longer counted in calls today, answered calls and reports; their number is shown apart.
- **Needs attention** also lists extensions that have a phone and are offline.
- The end-to-end test removes its own calls from the call records when it ends, and only those that are certainly its own.

### Fixed
- **System** → **Backups** could show the result of the backup before as the final one when a backup ended at just that moment.
- Grandstream phones are told to ask for their settings at every start (`P238`); they did so only after **Provision** → **Start**. As the same option checks for firmware, the PBX is now also their firmware server, and it has none: no phone takes firmware from the internet by itself. Phones that are already set up need **Provision** → **Start** once. Confirmed on a real GXP1625: after a change in the panel, switching the phone off and on is enough.

## v0.8.0 (in test, not released yet)

### Added
- Test lab in `tests/vmlab`: one command starts a throw-away Debian 13 virtual machine (QEMU/KVM) in the container `rpbx_isolab`, with UEFI or BIOS, with or without internet, viewable in a browser through an SSH tunnel. For development only; not part of an installation. See `tests/vmlab/README.md`.
- Phone networks and panel management networks are two separate lists (System page → Networks), each with several IPv4 subnets. A management change that leaves out your own address is refused; any other goes back by itself unless you confirm it within 60 seconds. `rpbx-admin list-networks` and `set-networks` do the same on the server.
- Ready-made images on GHCR (`ghcr.io/gid0ra/raushpbx-api`, `-web`, `-asterisk`), published for every release tag from this version on. An installation no longer builds anything.
- Signed releases (the tools; the updater will use them): each release gets a manifest with the digest of every image, signed with minisign. Devices know a primary and a spare public key and follow signed key replacements. See `docs/release-signing.md`.
- Optional host service `rpbx-hostd` (`deploy/hostd/install.sh`) for the few things the panel needs from the server itself, through a fixed list of commands. For now it shows the server's details on the System page.
- Panel over HTTPS on the LAN with `RPBX_PANEL_HTTPS=on` (off by default): port 443 for the management networks only, port 80 redirects, a certificate made on the server, `Secure` session cookie. The SSH tunnel keeps working. See section 25 of the admin guide.
- Certificate card on the System page: download the CA, make a new one after the server's address or name changed (the panel says when), or use your own certificate.
- Setup wizard on the first start: language, admin account, phone and management networks, time zone. It asks for a one-time code shown only on the server (`rpbx-admin setup-code`) and is closed for good once a user exists. Existing installations never see it.
- Backups in the panel: make, download, delete, and a daily or weekly schedule; the last seven are kept.
- Every backup is copied to an SFTP server or SMB share and checked there; the panel warns when a backup or copy failed or is overdue.
- Restore from the panel, also from an uploaded file, and from the setup wizard on a new server. A backup of the present state is made first; the networks and address of the server stay.
- Encrypted backup and restore on the command line (`rpbx-admin backup`, `rpbx-admin restore`): one file with everything, also for moving to another server. Run `sudo deploy/prepare-host.sh` once after the update. See section 20 of the admin guide.

- Updater for signed releases (`deploy/update`, installed with the host service): checks everything before anything stops, and goes back to the previous version by itself when the new one does not work or the power fails. The System page shows a new release and its notes, warns when calls are active and follows the update. See section 19 of the admin guide.
- Firewall for a server that only runs RaushPBX (`deploy/firewall/install.sh --default-drop`), on from the start in new installations: everything is closed except what phones, providers and admins need. It goes back by itself unless it is confirmed. Existing installations are not changed. See section 22 of the admin guide.

### Changed
- `deploy/docker-compose.yml` uses the released images. To build from source add `-f deploy/docker-compose.build.yml`; the update command in the admin guide changed accordingly.
- The PostgreSQL and Redis images are pinned by digest, so every installation of a version runs the same ones.
- Neutral defaults for new installs: `RPBX_DATA_DIR` is `/var/lib/raushpbx` and `RPBX_LAN_CIDR` has no default any more (it must be set). `gen-secrets.sh` no longer makes the two passwords for the automated checks; `gen-secrets.sh --selftest` does. An existing `.env` keeps working unchanged.
- `RPBX_LAN_CIDR` is now the first value of both network lists and stops counting once a list is saved in the panel. Asterisk takes the phone networks from the configuration the API writes: right after this update, phones may be refused for a few seconds until `rpbx_api` has started.
- The audit log and the login limit see the client's real address when the panel's web server passes it on.

### Fixed
- Cisco 7940/7960 phones did not register: in the second stage of their start they ask for their file with `./` before the name, and the TFTP server refused it. Only a leading `./` is accepted; every other path is still refused.
- Refused TFTP requests are in the log of `rpbx_prov` and in the audit log, with the reason (limited in number).
- Grandstream phones could not fetch their settings: the link in the panel and the one written into the phone (P237) ended in `/`, and the phone adds another. Both are now without it, and the server accepts the extra `/` from phones that still have the old link.
- Refused requests on port 8485 are logged and audited with the reason, without the secret part of the link (limited in number).
- The settings file for 7940/7960 clears the outbound proxy and the other lines that another PBX left in the phone.
- Phones page: MAC addresses in titles and questions keep their order in Persian, and the setup window says how to unlock a 7940/7960.

## v0.7.3 — 2026-12-27

End-to-end test and panel display fixes.

### Added
- End-to-end test in `tests/e2e` (one command, `tests/e2e/run.sh`): simulated phones make real calls with a two-way audio check, a trunk simulator stands in for the provider, and a real browser goes through every panel page in both languages, both themes, desktop and mobile. It uses only its own test data and removes it at the end. See `tests/e2e/README.md`.
  - It checks console errors in every create/edit/delete step, calls with G722 and PCMA as well as PCMU, empties `tests/e2e/out` first and exits non-zero when a test fails or a result file is missing.

### Fixed
- Call records: the note "(trunks tried)" shows only for calls that used a trunk; internal calls that rang several phones show just the number of attempts.
- Dashboard (Persian): the queue line no longer shows its parts in the wrong order.
- Persian: counts (extensions, attempts, holidays, import rows) are shown in Persian digits like the other numbers.

## v0.7.2 — 2026-12-26

Cisco 79xx registration fix.

### Fixed
- Cisco 79xx phones send from a random port but want answers on 5060, so they could not register. An extension whose phone is a Cisco 79xx now gets `force_rport = no` and `rewrite_contact = no`; all other extensions are unchanged. Their Contact address must be on the LAN. Adding, removing or changing such a phone (brand or extension) rewrites the configuration and reloads Asterisk.
- An extension with the 12-character password made for older Cisco phones (v0.7.1) stopped the Asterisk configuration from being written; such passwords are accepted now.

### Notes
- A softphone on the same extension as a Cisco 79xx phone may not work properly (see the admin guide).

## v0.7.1 — 2026-12-26

Older Cisco phones over TFTP ("v0.7.1 Cisco TFTP").

### Added
- Brand **Cisco 79xx (SIP firmware, TFTP)** on the Phones page: 7940/7960 (`SIP<MAC>.cnf`), 7941/7961, 7942/7962, 7945/7965, 7970/7975 (`SEP<MAC>.cnf.xml`), with an optional firmware load name.
- TFTP server in `rpbx_prov`: UDP 69 on the PBX's LAN address, LAN only, read only, with rate limits. A phone's own file (it holds the SIP password) is served only after an admin opens it in **Set up**, and closes when the extension registers or after 15 minutes, whichever comes first. Files without secrets (`XMLDefault.cnf.xml`, `SIPDefault.cnf`, `dialplan.xml`) and firmware files placed in `RPBX_DATA_DIR/tftp` are always served. Opens, fetches, refusals and closes are audited.
- **Set a 12-character password** for an extension used on an older Cisco phone (some firmware refuses long passwords); API `POST /api/extensions/{n}/regenerate-secret?length=12`.
- API: `GET/POST/DELETE /api/phones/{mac}/tftp`; phones have a `firmware` field (also in CSV).

### Changed
- `rpbx_prov` starts as root only to bind UDP 69, then runs as the `rpbx` user (all other capabilities dropped). It gets the AMI login to see registrations.
- Firewall rules (not installed by default) also allow UDP 69 from the LAN only.

### Upgrade
- `sudo ./deploy/prepare-host.sh` once (it adds the folder `RPBX_DATA_DIR/tftp`), then `docker compose … up -d --build`.

## v0.7.0 — 2026-12-25

Phone provisioning ("v0.7 Provisioning").

### Added
- Panel page Phones: desk phones by MAC address with brand, model, extension and a note; one phone per extension. CSV import (checked first, all rows or none), export and template. Admins change; operators read.
- Settings files for Yealink (`<mac>.cfg`), Grandstream (`cfg<mac>.xml`) and Cisco multiplatform / 3PCC (`<mac>.xml`) phones, and a settings list for any other SIP phone: extension, name, SIP password, server, voicemail `*97` with message light, NTP, the PBX time zone.
- Provisioning server `rpbx_prov`: plain HTTP on the PBX's LAN address, port 8485, LAN only. One random link per phone (show, renew, remove in the panel); a phone gets only its own file; every fetch is audited; limits per address. The phone list shows each phone's last fetch.
- Softphone setup: a one-time, 15-minute link for Linphone shown as a QR code; the QR code holds the link, not the password.
- API: `/api/phones`, `/api/phones/{mac}/provisioning`, `/api/phones/{mac}/config`, `/api/phones/softphone/{n}`.

### Changed
- An extension with a phone cannot be deleted.
- `rpbx_api` gets `RPBX_LAN_CIDR` and the optional `RPBX_PBX_ADDRESS`. Firewall rules (not installed by default) allow 8485 from the LAN only.

### Upgrade
- Nothing extra: `docker compose … up -d --build` adds the container `rpbx_prov`. If the server has more than one address in `RPBX_LAN_CIDR`, set `RPBX_PBX_ADDRESS` in `.env`.

### Not yet
- Older Cisco enterprise phones (TFTP), provisioning over HTTPS, one DHCP address for all phones, call recording, voicemail by email, Persian voice prompts

## v0.6.0 — 2026-12-24

Voicemail ("v0.6 Voicemail").

### Added
- Voicemail per extension (Asterisk `app_voicemail`): a call the phone does not answer (after 30 seconds, when busy, or when no phone is registered) goes to the extension's mailbox. Messages up to 3 minutes, 100 per mailbox.
- Voicemail PIN, 4–8 digits, stored encrypted; easy PINs (the extension number, one digit repeated, a run like 1234) are refused. Admins can show (audited) and renew it.
- `*97` on a phone: listen to its own mailbox, record greetings, change the PIN (saved back to the panel). The voice prompts are the standard English Asterisk prompts.
- Message light on phones that support it (MWI).
- Voicemail is a new destination for inbound routes (also outside office hours), menu keys, fallbacks and the default.
- Panel page Voicemail: every mailbox with new and heard messages; admins play messages in the browser (marks them heard), mark heard and delete. Every listen and delete is written to the audit log. Operators see the counts only.
- Call records: the result "Voicemail".
- API: `/api/voicemail`, `/api/extensions/{n}/voicemail-pin`, `/api/extensions/{n}/regenerate-voicemail-pin`.

### Changed
- Deleting an extension deletes its mailbox; a new extension starts with an empty one.
- The API's AMI user may also use voicemail actions (write class `user`).
- DTMF is no longer written to Asterisk's `full` log (it would show PINs).

### Upgrade
- Run `sudo ./deploy/prepare-host.sh` once before `docker compose … up -d --build`: it gives the voicemail directory the group rights the API needs.

### Not yet
- Call recording, phone provisioning, voicemail by email, Persian voice prompts

## v0.5.0 — 2026-12-23

Ring groups and call queues ("v0.5 Queues").

### Added
- Ring groups, numbers 2100–2199: up to 20 extensions that ring all together or one after another, a ring time, and a fallback when nobody answers.
- Call queues, numbers 2200–2299 (Asterisk `app_queue`): callers wait with music on hold; strategies all free members, in list order, take turns, idle the longest, fewest calls, at random; ring time per try, longest wait, most callers waiting, rest after a call, position announcement, and a fallback (after the longest wait, when full, or when no member is available).
- Ring group and queue are new destinations for inbound routes (also outside office hours), menu keys and fallbacks, the default, and each other's fallbacks. Phones can dial them directly.
- Dashboard: live call queue status, with callers waiting, the longest wait, answered and abandoned calls, and each member's state.
- Call records: ring groups and queues appear in the call's path and in the filter; the extension that answered a group or queue call is shown.
- Panel pages: Ring groups and Queues (admins change, operators read). API: `/api/ring-groups`, `/api/queues`, `/api/status/queues`.
- In use: a ring group or queue that something sends calls to cannot be deleted, nor an extension that is a member or a fallback.

### Upgrade
- Nothing to do beyond the usual update; the Asterisk image is rebuilt with `queues.conf` and `musiconhold.conf`.

### Not yet
- Voicemail, call recording, phone provisioning

## v0.4.0 — 2026-12-23

Voice menus ("v0.4 IVR").

### Added
- Sounds: upload WAV, MP3, OGG, M4A or FLAC (at most 10 MB and 5 minutes; converted on the server), listen in the browser, rename, replace, delete. Record on a phone: an admin opens recording for one extension for 10 minutes, then that phone dials `*77` (`#` to stop; `1` keep, `2` listen, `3` again).
- Voice menus (IVR), numbers 2000–2099: greeting, keys 0–9 * # to an extension, another menu, hang up or repeat; direct dial of extensions; wait time, tries, a sound for wrong keys, a fallback. At most 20 menus per call. Dial the number from a phone to try it.
- Inbound routes go to an extension, a voice menu or hang up; the default destination for other numbers too (hang up = refuse).
- Office hours: weekly time ranges (week starting Saturday), holidays, time zone (default Asia/Tehran). An inbound route with office hours sends calls outside them and on holidays to a second destination. The panel shows whether they are open now.
- Call records show the voice menus a call passed and the keys pressed (e.g. Main menu (1) → 1001), with a voice menu filter and a CSV column.
- Panel pages: Sounds, Voice menus, Office hours; destination pickers in the inbound route dialog and call settings. Admins change, operators read.
- API: `/api/sounds` (upload, audio, recording), `/api/menus`, `/api/schedules`; `destination`, `schedule_id` and `closed_destination` on inbound routes; `inbound_default` and `timezone` in call settings; `menus` and `?menu=` on call records. `extension` on inbound routes and `inbound_default_extension` still work.
- Something still in use cannot be deleted: an extension, sound or menu used by a menu, a menu used by a route or the default, office hours used by a route.

### Upgrade
- Run `sudo deploy/prepare-host.sh`: it adds the data directories `asterisk/sounds` and `asterisk/recordings`. Back up the sounds directory together with the database.

### Not yet
- Queues, voicemail, call recording, phone provisioning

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
