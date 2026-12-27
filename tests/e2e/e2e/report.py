"""Turns the results of the test phases (out/*.json) into out/results.md."""

import json
import sys
from pathlib import Path

ITEMS = {
    1: "Registration, wrong password, 600, internal call, transfer, hold",
    2: "Trunk: inbound, outbound, call permission, international closed",
    3: "Voice menu keys, office hours open and closed",
    4: "Ring group, queue, voicemail, *97",
    5: "Call records match the calls made",
    6: "Cisco phone: TFTP, registration from a random port, file closes",
    7: "20 calls at once, CPU and memory",
    8: "Restart of the rpbx_* containers",
    9: "Every page: fa/en, light/dark, desktop/mobile",
    10: "Create, edit, delete on every page; operator cannot change anything",
    11: "Console errors, untranslated text, RTL layout",
}
WORD = {"passed": "PASS", "failed": "FAIL", "skipped": "NOT TESTED"}


def main(out: Path) -> None:
    rows = []
    for phase in ("calls", "before-restart", "restart", "ui"):
        path = out / f"{phase}.json"
        if path.exists():
            rows += json.loads(path.read_text())
    lines = [
        "# RaushPBX end-to-end test",
        "",
        "| # | Test | Result | Details / reason |",
        "|---|---|---|---|",
    ]
    for r in sorted(rows, key=lambda r: (int(r["item"] or 99), r["test"])):
        text = r["reason"] if r["outcome"] != "passed" else r.get("details", "")
        text = text.replace("|", "/")
        lines.append(
            f"| {r['item']} | {r['title']} | {WORD.get(r['outcome'], r['outcome'])} | {text} |"
        )
    done = {int(r["item"]) for r in rows if r["item"]}
    for n, title in ITEMS.items():
        if n not in done:
            lines.append(f"| {n} | {title} | NOT TESTED | not run in this run |")
    counts = {w: sum(1 for r in rows if r["outcome"] == k) for k, w in WORD.items()}
    lines += ["", ", ".join(f"{w}: {c}" for w, c in counts.items())]
    (out / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
