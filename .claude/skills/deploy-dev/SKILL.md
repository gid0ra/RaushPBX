---
name: deploy-dev
description: Install the current build from source on a running RaushPBX test host without cutting calls.
---

# Deploy to a test host

Host name, paths and approvals are in `CLAUDE.local.md`. Without that file, stop and ask.
Never touch a container, network or volume whose name does not start with `rpbx`.

1. Active calls: `docker exec rpbx_asterisk asterisk -rx "core show channels count"`.
2. Backup: `docker exec rpbx_api rpbx-admin backup --saved-passphrase` (the pass phrase saved in the panel).
   `CLAUDE.local.md` says when a recent backup is enough. Never write the pass phrase to a file or read it
   from the database. If the option is not installed there yet, ask the owner to press the backup button.
   **If the backup fails, stop: install nothing.**
3. In the code folder: `git pull --ff-only`.
4. `deploy/up-from-source.sh 2>&1 | tail -n 20`. It leaves Asterisk running.
   - Exit 3: Asterisk must be replaced and nothing was installed. Tell the owner first, then run
     `deploy/up-from-source.sh --restart-asterisk`.
   - Exit 4: there is a call. Wait, never cut it.
5. Check: `docker ps --filter name=rpbx --format "{{.Names}} {{.Status}}"`; on a problem
   `docker logs --tail 40 <name>`.
6. Report what was installed and what the owner should test.
