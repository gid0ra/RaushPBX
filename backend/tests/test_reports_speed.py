"""Speed with many calls. Runs only when asked for: RPBX_TEST_MANY_CALLS=500000 (calls in one year,
about half a million records more for groups and queues)."""

import asyncio
import os
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from rpbx.db import make_engine
from rpbx.main import create_app

from .conftest import TEST_DATABASE_URL
from .test_trunks_integration import _clean, _schema, login  # noqa: F401

CALLS = int(os.environ.get("RPBX_TEST_MANY_CALLS", "0"))
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not CALLS, reason="RPBX_TEST_MANY_CALLS is not set"),
]

# Working hours are busier; every 3rd call goes to a group (3 records), every 7th waits in a queue.
FILL = """
INSERT INTO cdr (start, answer, "end", clid, src, dst, channel, dstchannel, lastapp, lastdata,
                 duration, billsec, disposition, uniqueid, linkedid, rpbx_direction, rpbx_from,
                 rpbx_to, rpbx_extension, rpbx_trunk, rpbx_ivr, rpbx_picked_up)
SELECT at, CASE WHEN ok THEN at + interval '8 s' END, at + make_interval(secs => 10 + talk),
       caller, caller, '2100', 'PJSIP/' || caller || '-' || i, 'PJSIP/' || ext || '-' || i,
       'Dial', repeat('x', 60), 10 + talk, CASE WHEN ok THEN talk ELSE 0 END,
       CASE WHEN ok THEN 'ANSWERED' ELSE 'NO ANSWER' END, i::text, i::text, direction, caller,
       CASE direction WHEN 'internal' THEN ext ELSE '02155550000' END,
       CASE direction WHEN 'inbound' THEN ext ELSE caller END,
       CASE direction WHEN 'internal' THEN NULL ELSE 'trunk-sim' END,
       CASE WHEN i % 3 = 0 THEN '2000:1/2100' END,
       CASE WHEN ok THEN extract(epoch FROM at)::bigint + 8 END
FROM (
  SELECT i, leg, (ARRAY['inbound', 'outbound', 'internal'])[1 + i % 3 * (i % 2)] AS direction,
         timestamptz '2026-01-01 00:00+03:30' + make_interval(secs => i::float8 * 31536000 / :n)
           AS at,
         CASE WHEN i % 3 * (i % 2) = 0 THEN '0912' || (1000000 + i % 90000)
              ELSE (1000 + i % 180)::text END AS caller,
         (1000 + (i * 7 + leg) % 180)::text AS ext, i % 240 AS talk, leg = 1 AND i % 4 > 0 AS ok
  FROM generate_series(1, :n) i
  CROSS JOIN LATERAL generate_series(1, CASE WHEN i % 3 = 0 THEN 3 ELSE 1 END) leg
) c
"""
QUEUES = """
INSERT INTO queue_log (time, callid, queuename, agent, event, data1, data2, data3)
SELECT start + make_interval(secs => step * 9), uniqueid, 'rpbx-220' || id % 4, 'NONE',
       (ARRAY['ENTERQUEUE', CASE WHEN id % 5 = 0 THEN 'ABANDON' ELSE 'CONNECT' END])[step + 1],
       '9', '1', '9'
FROM cdr CROSS JOIN generate_series(0, 1) step WHERE id % 7 = 0
"""
# Most answered calls have a survey, most of these a score.
SURVEYS = """
INSERT INTO queue_log (time, callid, queuename, agent, event, data1)
SELECT time + make_interval(secs => step * 60), callid, queuename, (1000 + id % 30)::text,
       (ARRAY['RPBXSURVEYON', 'RPBXSURVEY'])[step + 1],
       CASE WHEN step = 1 THEN (1 + id % 5)::text END
FROM queue_log CROSS JOIN generate_series(0, 1) step
WHERE event = 'CONNECT' AND (step = 0 OR id % 3 > 0)
"""


async def _fill() -> None:
    engine = make_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE cdr, queue_log"))
        await conn.execute(text(FILL.replace(":n", str(CALLS))))
        await conn.execute(text(QUEUES))
        await conn.execute(text(SURVEYS))
    async with engine.connect() as conn:
        conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text("VACUUM ANALYZE cdr"))
        await conn.execute(text("VACUUM ANALYZE queue_log"))
    await engine.dispose()


def test_a_month_opens_in_two_seconds(settings):
    asyncio.run(_fill())
    with TestClient(create_app(settings)) as client:
        admin = login(client, "admin")

        def seconds(path: str) -> float:
            begin = time.perf_counter()
            resp = admin.get(path)
            assert resp.status_code == 200, resp.text
            took = time.perf_counter() - begin
            print(f"{took:6.2f} s  {len(resp.content) / 1000:8.0f} kB  {path}")
            return took

        month = "from=2026-10-01&to=2026-10-31"
        window = "from=2026-10-01T00:00:00%2B03:30&to=2026-11-01T00:00:00%2B03:30"
        details = [
            seconds(f"/api/reports/queues/2201?{month}"),
            seconds(f"/api/reports/extensions/1005?{month}"),
            seconds(f"/api/reports/trends?{month}"),
            seconds(f"/api/reports/trends?{month}&queue=2201"),
            seconds("/api/reports/rates?to=2026-10-31"),
            seconds(f"/api/reports/survey?{month}"),
            seconds(f"/api/reports/survey?{month}&queue=2201"),
        ]
        for where in (
            "lost=any",
            "queue=2201&queue_result=answered",
            "extension=1005&role=missed",
            "queue=any&survey=low",
        ):
            seconds(f"/api/cdr?{window}&counted=true&{where}")
        first = seconds(f"/api/reports/calls?{month}")
        again = seconds(f"/api/reports/calls?{month}")
        body = admin.get(f"/api/reports/calls?{month}").json()
        assert body["totals"] == admin.get(f"/api/cdr/summary?{window}").json()
        assert body["totals"]["total"] > CALLS / 13 and body["queues"] and body["extensions"]
        seconds(f"/api/reports/calls.xlsx?{month}&lang=fa")
        seconds(f"/api/cdr/summary?{window}")
        seconds(f"/api/cdr?{window}")
        seconds(f"/api/cdr/export.xlsx?{window}&lang=fa")
        seconds("/api/reports/calls?from=2026-01-01&to=2026-12-31")
        seconds("/api/reports/trends?from=2026-01-01&to=2026-12-31")
        seconds("/api/reports/rates?to=2026-12-31&scale=months")
        seconds("/api/reports/survey?from=2026-01-01&to=2026-12-31&scale=months")
        seconds("/api/reports/calls.xlsx?from=2026-01-01&to=2026-12-31&lang=fa")
        assert max(first, again, *details) < 2
