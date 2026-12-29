"""Remove the call records of the end-to-end tests. Runs inside rpbx_api (see run.sh):

    docker exec -i rpbx_api python - [--delete] < tests/e2e/clean_calls.py > removed.json

Without --delete it only counts. The removed rows are written to standard output as JSON.

A call is a test call only when that is certain: every extension and every trunk in all of its
records was one the test user had created and not yet deleted when the call started (audit log).
So a call with a real extension stays, and so does one of a real extension 1900 to 1919.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from collections import defaultdict

TEST_USER = "selftest"
EXTENSION = re.compile(r"19[01][0-9]")
TRUNKS = ("e2esim", "e2eui")
CHANNEL = re.compile(r"PJSIP/(trunk-)?(.+)-[0-9a-f]+")

EVENTS = (
    "SELECT at, actor, action, target FROM audit_log WHERE action IN "
    "('extension.create', 'extension.delete', 'trunk.create', 'trunk.delete') ORDER BY id"
)


def windows(events) -> dict[tuple[str, str], list[list]]:
    """(kind, name) -> [created, deleted] of everything the test user created."""
    found: dict[tuple[str, str], list[list]] = defaultdict(list)
    for e in events:
        kind, action = e["action"].split(".")
        name = e["target"] or ""
        if not (EXTENSION.fullmatch(name) if kind == "extension" else name in TRUNKS):
            continue
        spans = found[kind, name]
        if spans and spans[-1][1] is None:
            spans[-1][1] = e["at"]
        if action == "create" and e["actor"] == TEST_USER:
            spans.append([e["at"], None])
    return found


def parties(record) -> set[tuple[str, str]]:
    """The extensions and trunks of a record."""
    out = set()
    for channel in (record["channel"], record["dstchannel"]):
        if m := CHANNEL.fullmatch(channel or ""):
            out.add(("trunk" if m.group(1) else "extension", m.group(2)))
        elif channel and not channel.startswith("Local/"):
            out.add(("other", channel))
    if record["rpbx_trunk"]:
        out.add(("trunk", record["rpbx_trunk"].removeprefix("trunk-")))
    if record["rpbx_extension"]:
        out.add(("extension", record["rpbx_extension"]))
    return out


def is_test_call(records, spans) -> bool:
    found = set().union(*(parties(r) for r in records))
    starts = [r["start"] for r in records]
    return (
        bool(found)
        and all(starts)
        and all(
            any(a <= min(starts) and (b is None or max(starts) <= b) for a, b in spans.get(p, ()))
            for p in found
        )
    )


async def main(delete: bool) -> None:
    from sqlalchemy import text  # here: the rest is tested without the packages of the API
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(os.environ["RPBX_DATABASE_URL"])
    async with engine.begin() as db:
        spans = windows((await db.execute(text(EVENTS))).mappings().all())
        calls = defaultdict(list)
        for r in (await db.execute(text("SELECT * FROM cdr ORDER BY id"))).mappings():
            calls[r["linkedid"] or r["uniqueid"] or f"id-{r['id']}"].append(dict(r))
        gone = [r for records in calls.values() if is_test_call(records, spans) for r in records]
        ids = [r["id"] for r in gone]
        callids = list({r["uniqueid"] for r in gone if r["uniqueid"]})
        by_call = {"callids": callids}
        events = await db.execute(
            text("SELECT * FROM queue_log WHERE callid = ANY(:callids) ORDER BY id"), by_call
        )
        rows = {"cdr": gone, "queue_log": [dict(e) for e in events.mappings()]}
        json.dump(rows, sys.stdout, default=str, ensure_ascii=False)
        sys.stdout.flush()
        if delete:
            await db.execute(text("DELETE FROM cdr WHERE id = ANY(:ids)"), {"ids": ids})
            await db.execute(text("DELETE FROM queue_log WHERE callid = ANY(:callids)"), by_call)
    await engine.dispose()
    print(
        f"{'removed' if delete else 'found'}: {len(ids)} call records and "
        f"{len(rows['queue_log'])} queue events of test calls; {len(calls)} calls in all",
        file=sys.stderr,
    )


if __name__ == "__main__":
    asyncio.run(main("--delete" in sys.argv[1:]))
