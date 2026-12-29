# End-to-end test

**English** · [فارسی](README.fa.md)

This test checks a running RaushPBX from the outside: simulated phones make real calls, and a real
browser uses the panel. It runs next to the live system and uses only its own test data.

## Run

On the PBX host, from the repository folder:

```bash
tests/e2e/run.sh            # calls and panel, without the restart test
tests/e2e/run.sh calls      # only the call tests
tests/e2e/run.sh ui         # only the panel tests
tests/e2e/run.sh restart    # only the restart test; refused during a call
tests/e2e/run.sh calls -k queue   # extra arguments go to pytest
```

The result table is in `tests/e2e/out/results.md`, the screenshots are in `tests/e2e/out/screens/`
and the simulated phones' logs are in `tests/e2e/out/phones/`. `out/` is ignored by Git and is
emptied at the start of each run. Every step runs, also after a failure; the exit code is 0 only when
all tests passed and every result file was written.

The first run builds the image `rpbx/e2e:dev` (pjsua, Python, Playwright with Chromium). The image
is about 1.4 GB.

## What it needs

- The RaushPBX containers running (`docker compose -p rpbx ...`), with the Asterisk image built.
- In `.env`: `RPBX_SELFTEST_PASSWORD`, `RPBX_SELFTEST_OPERATOR_PASSWORD` (users `selftest` and
  `selftest-op`, made with `rpbx-admin`; `./deploy/gen-secrets.sh --selftest` adds the two passwords), `RPBX_AMI_PASSWORD` and `RPBX_LAN_CIDR`. Another `.env`
  can be given with `RPBX_ENV_FILE=/path/.env`.
- Free UDP ports 5090, 5091 and 11000–11099 on 127.0.0.1 (the trunk simulator), and 5070 and
  21000–29000 on the PBX's LAN address (the simulated phones).

## What it touches

- Test data only: extensions 1900–1919, voice menus 2098–2099, ring groups 2197–2199, queues
  2298–2299, the trunk `e2esim`, the outbound route `e2eroute` (prefix 8), inbound routes
  02155590001–02155590009 and office hours whose names start with `E2E `. Before it starts, the test
  stops if any of extensions 1900–1919 exists and is not a test extension. At the end it removes all
  of its data, and the call records of its own calls (`clean_calls.py`): only calls whose every
  extension and trunk was a test one at that time. The removed records are kept in
  `removed-calls.json` with the results; `E2E_KEEP_DATA=1` keeps everything.
- No call goes to a real provider: the test trunk points at `rpbx_trunksim`, a second Asterisk on
  127.0.0.1:5090 that the script starts and removes.
- The restart test restarts every container of the Compose project `rpbx` (a short outage).
  It runs only when asked for by name, and not while there are active calls.
- Real settings (network, call-record retention) are not changed.

On a production PBX, turn the two test users off again after the test, and back on before the
next one. They are full panel accounts with passwords in `.env`:

```bash
docker exec rpbx_api rpbx-admin disable selftest
docker exec rpbx_api rpbx-admin disable selftest-op
# before the next test:
docker exec rpbx_api rpbx-admin enable selftest
docker exec rpbx_api rpbx-admin enable selftest-op
```

Do not run `tests/asterisk/smoke.sh` at the same time: it uses the same ports as the live system.

## What it checks

| # | Area |
|---|---|
| 1 | Registration, wrong password, echo test 600, internal call (PCMU, G722, PCMA), blind transfer, hold |
| 2 | Inbound and outbound calls over the trunk simulator, call permissions, international closed |
| 3 | Voice menu (keys, direct dial), office hours open and closed |
| 4 | Ring groups, queue, voicemail and `*97` |
| 5 | Call records match the calls made |
| 6 | Cisco 79xx: TFTP file only while open, registration from a random port, the file closes |
| 7 | 20 calls at once, with CPU and memory of Asterisk |
| 8 | Restart of all `rpbx_*` containers; everything comes back |
| 9 | Every page in Persian and English, light and dark, desktop and mobile (screenshots) |
| 10 | Create, edit and delete on every page; the operator cannot change anything |
| 11 | Console errors, untranslated text, right-to-left layout |

Two-way audio: each simulated phone plays its own tone (600 Hz, 1000 Hz, the simulator 1400 Hz)
and records what it hears; the test looks for the other side's tone in the recording.

The automatic layout checks do not see everything (for example text in the wrong order inside one
line), so look at the screenshots as well.
