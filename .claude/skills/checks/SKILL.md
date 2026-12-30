---
name: checks
description: Run RaushPBX tests and linters with little output - only the changed area while working, everything once before merge, and the end-to-end test.
---

# Checks

Keep output short: use `set -o pipefail` and end commands with `| tail -n 30`.
On a failure, read only the failing test's part.

## While working: only the changed area

| Changed | Run |
|---|---|
| `backend/` | in `backend/`: `ruff check . && ruff format --check .`, then `pytest -q -x tests/test_<area>.py` |
| `frontend/` | in `frontend/`: `npm run lint`, then `npm test -- --run <name>` |
| `frontend/locales/` | `python tests/repo/check_i18n.py frontend/locales` |
| `deploy/`, `tests/repo/` | `pytest -q tests/repo/<file>`, `shellcheck -S warning <script>` |
| `asterisk/`, `backend/src/rpbx/asterisk/` | `tests/asterisk/smoke.sh <image>` (Linux, Docker) |

Updater changes also need `tests/update/device.sh`, firewall changes `tests/firewall/scan.sh` (test lab).

## Once before merge

All of the above without a file filter, plus `npm run build`. CI runs the same; wait for its result once
(`gh pr checks <n>`) instead of checking again and again. On a failure: `gh run view <id> --log-failed | tail -n 40`.

## End-to-end (on a PBX host)

`tests/e2e/run.sh [calls|ui] [-k <name>]`: run the smallest part that covers the change.
`restart` (and `all`) replaces containers: follow the restart rules in `CLAUDE.local.md`.
Read `tests/e2e/out/results.md`, not the whole log.
