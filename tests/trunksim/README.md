# Test provider (`rpbx_trunksim`)

A second Asterisk, started from the RaushPBX image with this folder as `/etc/asterisk`. It plays a
SIP provider for tests: only on `127.0.0.1:5090`, RTP `11000-11099`, no ARI/AMI.

| Account | Value |
|---|---|
| Registration user | `9000` |
| Password | `SimTrunk-Pass-123` (test value, not a secret) |

- Calls from RaushPBX to any number are answered and logged as `RPBX-SIM-IN <number> FROM <caller id>`.
- A call with caller ID `666` is refused with 503 and logged as `RPBX-SIM-REFUSED <number>` (a broken provider, for failover tests).
- Numbers starting with `0559` are held for 15 seconds (concurrent call limit tests).
- Inbound test call to RaushPBX (caller ID `09123334444`): `docker exec rpbx_trunksim asterisk -rx "channel originate Local/<number>@sim-out application Wait 5"`

Start on the dev server (never in production): `docker compose -p rpbx -f deploy/docker-compose.yml -f deploy/docker-compose.build.yml --profile test up -d trunksim`.
