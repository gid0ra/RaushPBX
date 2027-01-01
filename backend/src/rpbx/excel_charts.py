"""The sheet with charts in the Excel file of a report, and the sheets its numbers are in.

They are charts of Excel itself: each one reads cells of the same file, so they can be edited, and
they change with a number. Rates are formulas for the same reason. The labels are text, because
Excel cannot work with Shamsi dates; the real date is in a column next to them. In Persian the time
runs from right to left.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from xlsxwriter.utility import quote_sheetname, xl_col_to_name, xl_rowcol_to_cell

from rpbx import shamsi
from rpbx.reports import Report

if TYPE_CHECKING:
    from rpbx.excel import Book

GREEN, BLUE, RED, LINE = "#0B7A66", "#4A6FD0", "#C4473A", "#D9D9D9"
WIDTH, HEIGHT, GAP = 640, 320, 16
ROW = 20  # pixels
LABELS = 16  # so many dates fit under a chart
ENOUGH_SCORES = 10  # with fewer, an average says little about a person
OFFICE_HOURS = (8, 17)  # shown also without calls, as in the panel


@dataclass(frozen=True)
class Rate:
    """``part / whole`` of two columns of the same row."""

    part: int
    whole: int
    value: float


@dataclass(frozen=True)
class Share:
    """The part this row has in the sum of a column with so many rows."""

    column: int
    rows: int
    value: float


@dataclass(frozen=True)
class Table:
    """A sheet that is written, with what charts need from it."""

    name: str
    heads: list[str]
    rows: list[list]

    def cells(self, column: int) -> str:
        letter = xl_col_to_name(column)
        return f"={quote_sheetname(self.name)}!${letter}$2:${letter}${len(self.rows) + 1}"

    def values(self, column: int) -> list:
        return [_plain(row[column]) for row in self.rows]

    def series(self, label: int, column: int, color: str, **options) -> dict:
        head = xl_rowcol_to_cell(0, column, row_abs=True, col_abs=True)
        return {
            "name": self.heads[column],
            "name_formula": f"={quote_sheetname(self.name)}!{head}",
            "name_data": [self.heads[column]],
            "categories": self.cells(label),
            "categories_data": self.values(label),
            "values": self.cells(column),
            # The file is written row by row and XlsxWriter cannot read them again. Programs that
            # do not calculate (a preview in a mail) show these.
            "values_data": self.values(column),
            "fill": {"color": color},
            **options,
        }


def _plain(value):
    """As a chart stores it: a date is the number of its day in Excel."""
    if isinstance(value, Rate | Share):
        return value.value
    if isinstance(value, date):
        return (value - date(1899, 12, 30)).days
    if isinstance(value, str):  # XlsxWriter escapes these in cells, not here: Excel would refuse
        return "".join(c for c in value if c >= " ")
    return value


def _rate(row: list, part: int, whole: int) -> Rate | None:
    """Nothing without calls: a gap in the line, not zero percent."""
    return Rate(part, whole, row[part] / row[whole]) if row[whole] else None


def _day(day: date, language: str) -> str:
    return shamsi.text(day) if language == "fa" else day.isoformat()


def _since(moment, zone: str) -> date | None:
    return moment and moment.astimezone(ZoneInfo(zone)).date()


class Charts:
    """Made before the sheets with the numbers, so that it stands in front of them."""

    def __init__(self, book: Book, dates: str):
        self.book, self.texts = book, book.texts
        self.sheet = book.page("report.charts")
        self.sheet.hide_gridlines(2)
        self.sheet.set_paper(9)  # A4; upright, so that the charts of a small team fit on a page
        self.sheet.fit_to_pages(1, 0)
        self.dates = dates
        self.found: list[tuple] = []  # chart, height
        self.empty: list[str] = []

    def add(self, kind: dict, title: str, series: Iterable[dict], x: dict, y: dict, height=HEIGHT):
        """``x``, ``y``: options of the axis with the labels and of the one with the values."""
        chart = self.book.book.add_chart(kind)
        series = list(series)
        for one in series:
            chart.add_series(one)
        font = {"size": 9, "color": "#404040"}
        chart.set_title({"name": title, "overlay": False, "name_font": {"size": 12, "bold": True}})
        # On the side, one under the other: this has the same order in both directions.
        side = "left" if self.book.rtl else "right"
        chart.set_legend({"none": True} if len(series) == 1 else {"position": side})
        across = kind["type"] == "bar"  # the names stand on the side, from top to bottom
        labels = {"num_font": font, "line": {"color": LINE}, "text_axis": True} | x
        values = {
            "num_font": font,
            "major_gridlines": {"visible": True, "line": {"color": LINE, "width": 0.75}},
            "line": {"none": True},
            "min": 0,
        } | y
        if across:
            labels["reverse"] = True
            values["reverse"] = self.book.rtl
            values["label_position"] = "high"  # under the chart, although the names are reversed
            chart.set_y_axis(labels)  # for XlsxWriter, x is always the axis from side to side
            chart.set_x_axis(values)
        else:
            labels["reverse"] = self.book.rtl  # puts the values on the right, too
            chart.set_x_axis(labels)
            chart.set_y_axis(values)
        chart.show_blanks_as("gap")
        self.found.append((chart, height))

    def finish(self) -> None:
        """Two charts side by side, under the days of the report."""
        self.sheet.write_string(0, 0, self.texts["report.charts"], self.book.title)
        self.sheet.write_string(1, 0, self.dates)
        row = 2
        if not self.found:
            self.empty = [self.texts["report.noCharts"]]
        for text in self.empty:
            self.sheet.write_string(row, 0, text)
            row += 1
        top = (row + 1) * ROW
        for left in range(0, len(self.found), 2):
            pair = self.found[left : left + 2]
            for i, (chart, height) in enumerate(pair):
                chart.set_size({"width": WIDTH, "height": height})
                place = {"x_offset": GAP + i * (WIDTH + GAP), "y_offset": top % ROW}
                self.sheet.insert_chart(top // ROW, 0, chart, place | {"object_position": 3})
            top += max(height for _, height in pair) + GAP


def _every(count: int) -> dict:
    step = -(-count // LABELS)
    return {"interval_unit": step, "interval_tick": step}


def add(charts: Charts, report: Report, days: Table, trends: dict, rates: dict) -> None:
    """``trends``: ``report_trends.trends`` of all calls; ``rates``: ``report_trends.rates`` by
    scale."""
    book, texts, language = charts.book, charts.texts, charts.book.language

    def draw(known: bool, title: str, *rest, **options) -> None:
        if known:
            charts.add(*rest[:1], title, *rest[1:], **options)
        else:
            charts.empty.append(f"{title}: {texts['noData']}")

    def line(table: Table, label: int, column: int, labels: bool) -> dict:
        few = len(table.rows) <= 4 * LABELS
        marker = {"type": "circle", "size": 6, "fill": {"color": GREEN}, "border": {"none": True}}
        below = {"value": True, "position": "above", "num_format": "0%", "font": {"size": 9}}
        return table.series(
            label,
            column,
            GREEN,
            # Points for every day of a year would hide the line.
            line={"color": GREEN, "width": 2.25 if few else 1.25},
            marker=marker if few else {"type": "none"},
            **({"data_labels": below} if labels else {}),
        )

    percent = {"num_format": "0%", "max": 1}

    def whole(*columns: list) -> dict:
        """Few calls give steps of a half: without places they would read 0, 1, 1, 2, 2."""
        most = max((n for column in columns for n in column if n), default=0)
        return {"num_format": "#,##0" if most > 10 else "General"}

    # Incoming calls per day, from the sheet with the days.
    label = 1 if language == "fa" else 0
    answered, missed = (days.heads.index(texts[f"col.inbound_{k}"]) for k in ("answered", "missed"))
    draw(
        any(days.values(answered)) or any(days.values(missed)),
        texts["chart.days"],
        {"type": "column", "subtype": "stacked"},
        [
            days.series(label, answered, GREEN, gap=40),
            days.series(label, missed, RED),
        ],
        _every(len(days.rows)) | {"num_format": "yyyy-mm-dd"},
        whole(days.values(answered), days.values(missed)),
    )

    # Answer rate, by week and by month.
    for scale in ("weeks", "months"):
        found = rates[scale]
        since = _since(found["since"], report.period.zone)
        rows = []
        for span in found["spans"]:
            first, last = span["first"], span["last"]
            stored = since is not None and last >= since
            text = _day(first, language)
            note = "" if stored else texts["noData"]
            if stored and (not span["finished"] or first < since):
                note = texts["note.part"]
            row = [text if scale == "weeks" else text[:7], first, last, *[None] * 4, note]
            if stored:
                row[3:6] = span["answered"], span["total"] - span["answered"], span["total"]
                row[6] = _rate(row, 3, 5)
            rows.append(row)
        table = book.sheet(
            f"report.{scale}",
            [
                (scale, 14),
                ("first", 18),
                ("last", 18),
                ("answered", 16),
                ("missed", 16),
                ("known", 16),
                ("rate", 12),
                ("note", 30),
            ],
            rows,
            keep=True,
        )
        draw(
            any(row[6] for row in rows),
            texts[f"report.{scale}"],
            {"type": "line"},
            [line(table, 0, 6, labels=True)],
            {},
            percent,
        )

    # Answered within the target, per day.
    since, today = _since(trends["queues_since"], report.period.zone), trends["today"]
    rows = []
    for day in trends["days"]:
        row = [day["date"], shamsi.text(day["date"]), None, None, None]
        if since and since <= day["date"] <= today:
            row[2:4] = day["answered"], day["in_target"]
            row[4] = _rate(row, 3, 2)
        rows.append(row)
    table = book.sheet(
        "report.inTarget",
        [("date", 18), ("dateShamsi", 18), ("answered", 16), ("in_target", 18), ("rate", 12)],
        rows,
        keep=True,
    )
    draw(
        any(row[4] for row in rows),
        texts["chart.target"],
        {"type": "line"},
        [line(table, label, 4, labels=len(rows) <= LABELS)],
        _every(len(rows)) | {"num_format": "yyyy-mm-dd"},
        percent,
    )

    # Length of the conversations.
    rows = [
        [f"{s['start'] // 60}-{s['end'] // 60}" if s["end"] else f"{s['start'] // 60}+", s["count"]]
        for s in trends["lengths"]
    ]
    table = book.sheet("report.lengths", [("minutes", 24), ("answered", 16)], rows, keep=True)
    draw(
        any(table.values(1)),
        texts["chart.lengths"],
        {"type": "column"},
        [table.series(0, 1, GREEN, gap=60, data_labels={"value": True, "font": {"size": 9}})],
        {},
        whole(table.values(1)),
    )

    # The queue members next to each other, by name as in the panel: no ranking.
    rows = []
    for m in trends["members"]:
        named = m["name"] and m["name"] != m["number"]
        row = [f"{m['name']} ({m['number']})" if named else m["number"], m["number"], m["name"]]
        row += [m["answered"], None, m["not_picked_up"], m["talk_average"], m["ring_average"]]
        if trends["answered"]:
            row[4] = Share(3, len(trends["members"]), m["answered"] / trends["answered"])
        rows.append(row)
    table = book.sheet(
        "report.compare",
        [
            ("member", 30),
            ("number", 10),
            ("name", 24),
            ("answered", 16),
            ("share", 16),
            ("not_picked_up", 20),
            ("talk_average", 24),
            ("ring_average", 24),
        ],
        rows,
        keep=True,
    )
    tall = max(HEIGHT, 110 + 34 * len(rows))
    draw(
        bool(rows),
        texts["chart.members"],
        {"type": "bar"},
        [table.series(0, 3, GREEN, gap=50), table.series(0, 5, BLUE)],
        {},
        whole(table.values(3), table.values(5)),
        height=tall,
    )
    if any(table.values(6)):
        charts.add(
            {"type": "bar"},
            texts["chart.talk"],
            [table.series(0, 6, GREEN, gap=70, data_labels={"value": True, "font": {"size": 9}})],
            {},
            whole(table.values(6)),
            height=tall,
        )
    _week(book, report, trends)


def _week(book: Book, report: Report, trends: dict) -> None:
    """Weekdays and hours with a colour for each number: Excel has no chart of this kind."""
    average = len(report.period.days) > 7
    counts = {(h["weekday"], h["hour"]): h["count"] for h in trends["hours"]}
    used = {hour for _, hour in counts}
    hours = range(min(OFFICE_HOURS[0], *used, 23), max(OFFICE_HOURS[1], *used, 0) + 1)
    rows = []
    for day in (6, 7, 1, 2, 3, 4, 5) if book.language == "fa" else range(1, 8):
        known = trends["weekdays"][day]
        days = known if average else 1
        numbers = [counts.get((day, hour), 0) / days if known else None for hour in hours]
        rows.append([book.texts[f"weekday.{day}"], *numbers])
    # One week or less: the counts themselves. Longer: an average, as in the panel.
    title = book.texts["col.weekAverage" if average else "col.weekCount"]
    book.shades("report.week", [title, *map(str, hours)], rows)


def add_survey(charts: Charts, report: Report, survey: dict) -> None:
    """Scores of the survey after a call in a queue (``report_survey``)."""
    book, texts, zone = charts.book, charts.texts, report.period.zone
    since = _since(survey["since"], zone)
    if not survey["asked"] and not any(s["asked"] for s in survey["spans"]["months"]):
        charts.empty.append(f"{texts['report.survey']}: {texts['noSurvey']}")
        return
    score = {"num_format": "0", "min": 1, "max": 5, "major_unit": 1}
    shown = {"value": True, "font": {"size": 9}}

    rows = [[s["score"], s["count"]] for s in reversed(survey["scores"])]
    table = book.sheet("report.survey", [("score", 14), ("scored", 16)], rows, keep=True)
    if survey["scored"]:
        bars = table.series(0, 1, GREEN, gap=60, data_labels=shown)
        most = max(table.values(1))
        whole = {"num_format": "#,##0" if most > 10 else "General"}
        charts.add({"type": "column"}, texts["report.survey"], [bars], {}, whole)
    else:
        charts.empty.append(f"{texts['report.survey']}: {texts['noSurvey']}")

    for scale in ("weeks", "months"):
        rows = []
        for span in survey["spans"][scale]:
            first, last = span["first"], span["last"]
            text = _day(first, book.language)
            row = [text if scale == "weeks" else text[:7], first, last, *[None] * 4, ""]
            if last < since:
                row[7] = texts["noData"]
            else:
                row[3:5] = span["asked"], span["scored"]
                row[5] = Rate(4, 3, span["scored"] / span["asked"]) if span["asked"] else None
                row[6] = span["average"]
                if not span["finished"] or first < since:
                    row[7] = texts["note.part"]
            rows.append(row)
        table = book.sheet(
            f"report.survey_{scale}",
            [
                (scale, 14),
                ("first", 18),
                ("last", 18),
                ("asked", 20),
                ("scored", 16),
                ("took_part", 16),
                ("average", 16),
                ("note", 30),
            ],
            rows,
            keep=True,
        )
        if any(table.values(6)):
            line = table.series(
                0,
                6,
                GREEN,
                line={"color": GREEN, "width": 2.25},
                marker={
                    "type": "circle",
                    "size": 6,
                    "fill": {"color": GREEN},
                    "border": {"none": True},
                },
                data_labels=shown | {"position": "above", "num_format": "0.0"},
            )
            charts.add({"type": "line"}, texts[f"report.survey_{scale}"], [line], {}, score)

    rows = [
        [
            m["number"],
            m["name"],
            m["asked"],
            m["scored"],
            Rate(3, 2, m["scored"] / m["asked"]) if m["asked"] else None,
            m["average"],
            texts["note.few"] if m["scored"] < ENOUGH_SCORES else "",
        ]
        for m in survey["members"]
    ]
    columns = [("number", 10), ("name", 24), ("asked", 20), ("scored", 16), ("took_part", 16)]
    book.sheet("report.survey_members", [*columns, ("average", 16), ("note", 30)], rows)

    def moment(value) -> str | object:
        return value and value.astimezone(ZoneInfo(zone))

    book.sheet(
        "report.survey_low",
        [
            ("score", 10),
            ("start", 20),
            ("startShamsi", 20),
            ("from", 18),
            ("queue", 10),
            ("number", 10),
            ("name", 24),
            ("done_at", 22),
            ("done_by", 18),
        ],
        (
            [
                low["score"],
                moment(low["start"]),
                f"{shamsi.text(moment(low['start']).date())} {moment(low['start']):%H:%M:%S}",
                low["caller"],
                low["queue"],
                low["member"],
                low["member_name"],
                moment(low["done_at"]),
                low["done_by"],
            ]
            for low in survey["low"]
        ),
    )
