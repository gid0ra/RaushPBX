"""The charts in the Excel file of a report: real ones, with their numbers in the same file."""

import io
import zipfile
from datetime import datetime
from xml.etree import ElementTree

import openpyxl
import pytest

from rpbx.excel import texts
from rpbx.excel_charts import Table

from .test_report_details_integration import PERIOD, admin  # noqa: F401
from .test_trunks_integration import _clean, _schema  # noqa: F401

pytestmark = pytest.mark.integration
# ruff: noqa: F811

CHART = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


def charts(content: bytes) -> dict[str, list[dict]]:
    """Title -> series of every chart: what its name, labels and values refer to, and the copy of
    these cells that is stored in the chart."""
    found = {}
    with zipfile.ZipFile(io.BytesIO(content)) as file:
        names = file.namelist()
        assert not [n for n in names if "media" in n or "externalLink" in n]
        for name in (n for n in names if n.startswith("xl/charts/chart")):
            root = ElementTree.fromstring(file.read(name))  # noqa: S314  our own file
            title = "".join(root.find(f".//{CHART}title").itertext())
            found[title] = [
                {
                    part: (
                        ser.find(f"{CHART}{part}//{CHART}f").text,
                        [v.text for v in ser.iterfind(f"{CHART}{part}//{CHART}v")],
                    )
                    for part in ("tx", "cat", "val")
                }
                for ser in root.iter(f"{CHART}ser")
            ]
    return found


@pytest.mark.parametrize("lang", ["en", "fa"])
def test_charts_in_excel(admin, lang):
    resp = admin.get(f"/api/reports/calls.xlsx?{PERIOD}&lang={lang}")
    words = texts(lang)
    values = openpyxl.load_workbook(io.BytesIO(resp.content), data_only=True)
    formulas = openpyxl.load_workbook(io.BytesIO(resp.content))
    found = charts(resp.content)
    assert found.keys() == {
        words[k] for k in ("chart.days", "report.weeks", "report.months", "chart.target",
                           "chart.lengths", "chart.members", "chart.talk")
    }  # fmt: skip
    for series in found.values():
        for ser in series:
            for ref, stored in ser.values():
                name, _, cells = ref.rpartition("!")
                sheet = values[name.strip("'")]  # a sheet of this file
                cells = sheet[cells.replace("$", "")]
                cells = [c[0].value for c in cells] if isinstance(cells, tuple) else [cells.value]
                plain = [
                    (c - datetime(1899, 12, 30)).days if isinstance(c, datetime) else c
                    for c in cells
                    if c is not None
                ]
                stored = [v for v in stored if v]
                if plain and isinstance(plain[0], str):
                    assert stored == plain
                else:
                    assert [float(v) for v in stored] == pytest.approx(plain)
    # The numbers of the panel.
    trends = admin.get(f"/api/reports/trends?{PERIOD}").json()

    def column(key: str, n: int) -> list:
        return [r[n] for r in values[words[key]].iter_rows(min_row=2, values_only=True)]

    assert column("report.lengths", 1) == [s["count"] for s in trends["lengths"]]
    assert sum(n or 0 for n in column("report.inTarget", 3)) == sum(
        d["in_target"] for d in trends["days"]
    )
    members = [(m["number"], m["answered"], m["not_picked_up"]) for m in trends["members"]]
    compared = (column("report.compare", n) for n in (1, 3, 5))
    assert list(zip(*compared, strict=True)) == members
    for scale, count in (("weeks", 8), ("months", 12)):
        rates = admin.get(
            "/api/reports/rates", params={"to": PERIOD[-10:], "scale": scale, "lang": lang}
        ).json()
        sheet = formulas[words[f"report.{scale}"]]
        rows = list(values[sheet.title].iter_rows(min_row=2, values_only=True))
        assert [(r[3] or 0, r[5] or 0) for r in rows] == [
            (s["answered"], s["total"]) for s in rates["spans"]
        ]
        assert len(rows) == count and [r[1].date().isoformat() for r in rows] == [
            s["first"] for s in rates["spans"]
        ]
        # A rate is worked out in the file, and empty without calls.
        for n, row in enumerate(rows, start=2):
            assert sheet.cell(n, 7).value == (f"=D{n}/F{n}" if row[5] else None)


@pytest.mark.parametrize("period", [PERIOD, "from=2026-12-01&to=2026-12-31"])
def test_hours_of_the_week_in_excel(admin, period):
    """A few days: the counts. More than a week: the average of a weekday, as in the panel."""
    resp = admin.get(f"/api/reports/calls.xlsx?{period}&lang=en")
    trends = admin.get(f"/api/reports/trends?{period}").json()
    words = texts("en")
    rows = list(openpyxl.load_workbook(io.BytesIO(resp.content))[words["report.week"]].values)
    assert rows[0][0] == words["col.weekCount" if period == PERIOD else "col.weekAverage"]
    cells = {
        (row[0], hour): n
        for row in rows[1:]
        for hour, n in zip(rows[0][1:], row[1:], strict=True)
        if n
    }
    assert trends["hours"] and len(cells) == len(trends["hours"])
    for h in trends["hours"]:
        days = 1 if period == PERIOD else trends["weekdays"][str(h["weekday"])]
        name = words[f"weekday.{h['weekday']}"]
        assert cells[(name, str(h["hour"]))] == pytest.approx(h["count"] / days)


def test_excel_without_calls_has_a_sentence_and_no_charts(admin):
    resp = admin.get("/api/reports/calls.xlsx?from=2024-01-01&to=2024-01-31&lang=en")
    assert charts(resp.content) == {}
    lines = [
        r[0]
        for r in openpyxl.load_workbook(io.BytesIO(resp.content))["Charts"].iter_rows(
            values_only=True
        )
    ]
    assert lines[2] == texts("en")["report.noCharts"]


def test_odd_letters_in_a_name_do_not_break_the_file():
    """The copy of the labels in a chart is XML as well."""
    table = Table("Sheet", ["Member", "Calls"], [["=A & <b>\x01\x0b", 1]])
    assert table.series(0, 1, "#000000")["categories_data"] == ["=A & <b>"]
