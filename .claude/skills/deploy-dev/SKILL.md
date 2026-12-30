---
name: deploy-dev
description: Install the current build from source on a running RaushPBX test host without cutting calls.
---

# Deploy to a test host

Host name, paths and approvals are in `CLAUDE.local.md`. Without that file, stop and ask.
Never touch a container, network or volume whose name does not start with `rpbx`.

1. Active calls: `docker exec rpbx_asterisk asterisk -rx "core show channels count"`.
2. Backup: `rpbx-admin backup` in `rpbx_api` (see `docs/admin-guide.md`). The pass phrase belongs to the
   owner: never write it into the repository; without an agreed way to give it, ask.
3. In the code folder: `git pull --ff-only`.
4. `deploy/up-from-source.sh 2>&1 | tail -n 20`. It leaves Asterisk running.
   - Exit 3: Asterisk must be replaced and nothing was installed. Tell the owner first, then run
     `deploy/up-from-source.sh --restart-asterisk`.
   - Exit 4: there is a call. Wait, never cut it.
5. Check: `docker ps --filter name=rpbx --format "{{.Names}} {{.Status}}"`; on a problem
   `docker logs --tail 40 <name>`.
6. Report what was installed and what the owner should test.
