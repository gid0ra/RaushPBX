"""Excel files (xlsx) of the call list and of a report, with headings in English or Persian.

Text goes in with ``write_string`` only, so nothing a caller or a user typed can become a formula or
a link, and numbers of phones keep their zeros. Gregorian dates are real dates; Shamsi dates are
text (1405/10/08), because Excel cannot calculate with them.
"""

import json
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from functools import cache
from importlib.resources import files
from typing import BinaryIO
from zoneinfo import ZoneInfo

import xlsxwriter
from xlsxwriter.utility import xl_col_to_name, xl_rowcol_to_cell

from rpbx import excel_charts, shamsi
from rpbx.call_records import Call, MenuStep
from rpbx.excel_charts import Rate, Share, Table
from rpbx.reports import COUNTS, EXTENSION_COUNTS, QUEUE_COUNTS, Report

MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
LANGUAGES = ("en", "fa")
_DATE, _TIME, _PERCENT, _NUMBER = "yyyy-mm-dd", "yyyy-mm-dd hh:mm:ss", "0%", "[=0]0;[<0.1]0.00;0.0"
_SCORE = "0.0"


@cache
def texts(language: str) -> dict[str, str]:
    return json.loads((files("rpbx") / "texts" / f"{language}.json").read_text("utf-8"))


def menu_text(steps: Iterable[MenuStep]) -> str:
    """``2000(1) > 2001(-)``"""
    return " > ".join(f"{s.number}({','.join(s.keys)})" if s.keys else s.number for s in steps)


class Book:
    def __init__(self, out: BinaryIO, language: str):
        self.language = language
        self.texts = texts(language)
        self.rtl = language == "fa"
        self.book = xlsxwriter.Workbook(
            out,
            {
                "constant_memory": True,  # rows go to a temporary file, not to memory
                "strings_to_formulas": False,
                "strings_to_urls": False,
                "strings_to_numbers": False,
            },
        )
        self.head = self.book.add_format({"bold": True, "bottom": 1, "text_wrap": True})
        self.hour = self.book.add_format({"bold": True, "bottom": 1, "align": "center"})
        self.title = self.book.add_format({"bold": True, "font_size": 14})
        self.formats = {
            f: self.book.add_format({"num_format": f}) for f in (_DATE, _TIME, _PERCENT, _SCORE)
        }
        self.shade = self.book.add_format({"num_format": _NUMBER, "align": "center"})
        self.text_format = self.book.add_format({"num_format": "@"})

    def page(self, name: str):
        """An empty sheet. ``name``: key of its text."""
        sheet = self.book.add_worksheet(self.texts[name])
        if self.rtl:
            sheet.right_to_left()
        return sheet

    def sheet(
        self, name: str, columns: list[tuple[str, int]], rows: Iterable[list], keep: bool = False
    ) -> Table | None:
        """Headings and rows. ``keep``: gives the rows back for charts, so only for short lists."""
        sheet = self.page(name)
        heads = [self.texts[f"col.{key}"] for key, _ in columns]
        sheet.freeze_panes(1, 0)
        for i, (_, width) in enumerate(columns):
            sheet.set_column(i, i, width)
            sheet.write_string(0, i, heads[i], self.head)
        if keep:
            rows = list(rows)
        n = 0
        for n, row in enumerate(rows, start=1):
            for i, value in enumerate(row):
                self._cell(sheet, n, i, value)
        sheet.autofilter(0, 0, n, len(columns) - 1)
        # Phone numbers are text on purpose: no green marks for them.
        sheet.ignore_errors({"number_stored_as_text": f"A1:Z{n + 1}"})
        return Table(self.texts[name], heads, rows) if keep else None

    def shades(self, name: str, heads: list[str], rows: list[list]) -> None:
        """A small table of numbers with a colour scale: darker means more."""
        sheet = self.page(name)
        sheet.freeze_panes(1, 1)
        sheet.set_column(0, 0, 16)
        sheet.set_column(1, len(heads) - 1, 7)
        for i, head in enumerate(heads):
            sheet.write_string(0, i, head, self.hour if i else self.head)
        for n, (head, *numbers) in enumerate(rows, start=1):
            sheet.write_string(n, 0, head)
            for i, value in enumerate(numbers, start=1):
                if value is not None:
                    sheet.write_number(n, i, value, self.shade)
        scale = {"type": "2_color_scale", "min_color": "#FFFFFF", "max_color": "#5DB8A6"}
        sheet.conditional_format(1, 1, len(rows), len(heads) - 1, scale)
        sheet.ignore_errors({"number_stored_as_text": "A1:Z1"})

    def _cell(self, sheet, row: int, column: int, value) -> None:
        if value is None or value == "":
            return
        if isinstance(value, Rate):
            part, whole = (xl_rowcol_to_cell(row, c) for c in (value.part, value.whole))
            sheet.write_formula(
                row, column, f"={part}/{whole}", self.formats[_PERCENT], value.value
            )
        elif isinstance(value, Share):
            letter, cell = xl_col_to_name(value.column), xl_rowcol_to_cell(row, value.column)
            total = f"SUM(${letter}$2:${letter}${value.rows + 1})"
            sheet.write_formula(
                row, column, f"={cell}/{total}", self.formats[_PERCENT], value.value
            )
        elif isinstance(value, datetime):
            sheet.write_datetime(row, column, value.replace(tzinfo=None), self.formats[_TIME])
        elif isinstance(value, date):
            sheet.write_datetime(row, column, value, self.formats[_DATE])
        elif isinstance(value, int):
            sheet.write_number(row, column, value)
        elif isinstance(value, float):
            sheet.write_number(row, column, value, self.formats[_SCORE])
        else:
            sheet.write_string(row, column, value, self.text_format)


def _file(language: str, fill: Callable[[Book], None]) -> BinaryIO:
    """The finished file, on disk and already without a name: it is gone when it is closed."""
    out = tempfile.TemporaryFile(prefix="rpbx-excel-")  # noqa: SIM115
    try:
        book = Book(out, language)
        fill(book)
        book.book.close()
        out.seek(0)
    except BaseException:
        out.close()
        raise
    return out


CALL_COLUMNS = [
    ("start", 20),
    ("startShamsi", 20),
    ("direction", 10),
    ("from", 18),
    ("to", 18),
    ("extension", 10),
    ("trunk", 14),
    ("result", 18),
    ("duration", 12),
    ("talk", 12),
    ("menus", 28),
]


@dataclass(frozen=True)
class SheetPrompt:
    no: int
    name: str
    text: str
    tone: str
    area: str


def recording_sheet(prompts: Iterable[SheetPrompt], language: str) -> BinaryIO:
    """What a speaker reads, in order. A file named by its number (001.wav) finds its prompt."""
    columns = [("no", 8), ("file", 26), ("say", 80), ("tone", 46), ("area", 18)]

    def fill(book: Book) -> None:
        rows = (
            [f"{p.no:03}.wav", f"{p.name}.wav", p.text, book.texts[f"tone.{p.tone}"],
             book.texts[f"area.{p.area}"]]
            for p in prompts
        )  # fmt: skip
        book.sheet("sheet.prompts", columns, rows)
        hints = ([book.texts[f"sheet.hint.{i}"]] for i in range(1, 7))
        book.sheet("sheet.settings", [("hint", 110)], hints)

    return _file(language, fill)


def calls_file(calls: Iterable[Call], zone: str, language: str) -> BinaryIO:
    tz = ZoneInfo(zone)

    def row(book: Book, c: Call) -> list:
        start = c.start.astimezone(tz) if c.start else None
        return [
            start,
            f"{shamsi.text(start.date())} {start:%H:%M:%S}" if start else "",
            book.texts[f"direction.{c.direction}"],
            c.from_number,
            c.to_number,
            c.extension,
            c.trunk,
            book.texts[f"result.{c.result}"],
            c.duration,
            c.talk,
            menu_text(c.menus),
        ]

    def fill(book: Book) -> None:
        book.sheet("calls.sheet", CALL_COLUMNS, (row(book, c) for c in calls))

    return _file(language, fill)


MEMBER_COLUMNS = ("answered", "not_picked_up", "talk")


def _summary(book: Book, report: Report, before: Report) -> Iterable[list]:
    """The main numbers next to those of the period before; empty where nothing was stored."""

    def numbers(r: Report) -> dict[str, int | None]:
        """Empty when the records begin after the first day: a part would look too small."""

        def known(since: datetime | None) -> bool:
            return since is not None and since.astimezone(ZoneInfo(r.period.zone)).date() <= (
                r.period.first
            )

        calls = {k: r.totals[k] for k in COUNTS} | {f"lost_{k}": n for k, n in r.lost.items()}
        queues = {f"queue_{k}": r.queue_totals.get(k) for k in QUEUE_COUNTS}
        if not known(r.calls_since):
            calls = dict.fromkeys(calls)
        if not known(r.queues_since):
            queues = dict.fromkeys(queues)
        return calls | queues

    period = numbers(report)
    if any(report.totals.values()):  # the first days of a new PBX: show what there is
        period |= report.totals | {f"lost_{k}": n for k, n in report.lost.items()}
    if report.queue_totals["entered"]:
        period |= {f"queue_{k}": n for k, n in report.queue_totals.items()}
    previous = numbers(before)
    for key, value in period.items():
        group, _, name = key.partition("_") if key.startswith("queue_") else ("", "", key)
        label = book.texts[f"col.{name}"]
        if group:
            label = f"{book.texts['report.queues']}: {label}"
        no_data = book.texts["noData"]
        yield [
            label,
            no_data if value is None and not _is_wait(name) else value,
            no_data if previous[key] is None and not _is_wait(name) else previous[key],
        ]


def _is_wait(name: str) -> bool:
    """Empty when nobody was answered, not only when nothing was stored."""
    return name.startswith("wait_")


def report_file(
    report: Report,
    before: Report,
    members: dict[str, list[dict]],
    trends: dict,
    rates: dict[str, dict],
    survey: dict,
    language: str,
) -> BinaryIO:
    """``trends`` and ``rates`` (by scale): of ``report_trends``, for the charts. ``survey``: of
    ``report_survey``, with its spans by scale."""
    counts = [(key, 12) for key in COUNTS]

    def day_text(day: date) -> str:
        return shamsi.text(day) if language == "fa" else day.isoformat()

    def dates(r: Report) -> str:
        return f"{day_text(r.period.first)} - {day_text(r.period.last)}"

    def fill(book: Book) -> None:
        book.sheet(
            "report.summary",
            [("measure", 44), ("period", 26), ("before", 26)],
            [
                [book.texts["report.dates"], dates(report), dates(before)],
                [book.texts["report.zone"], report.period.zone, before.period.zone],
                [book.texts["report.target"], report.target, before.target],
                *_summary(book, report, before),
            ],
        )
        charts = excel_charts.Charts(book, f"{book.texts['report.dates']}: {dates(report)}")
        days = book.sheet(
            "report.days",
            [("date", 14), ("dateShamsi", 14), *counts],
            ([d["date"], shamsi.text(d["date"]), *(d[k] for k in COUNTS)] for d in report.days),
            keep=True,
        )
        book.sheet(
            "report.hours",
            [("weekday", 14), ("hour", 8), *counts],
            (
                [book.texts[f"weekday.{h['weekday']}"], h["hour"], *(h[k] for k in COUNTS)]
                for h in report.hours
            ),
        )
        book.sheet(
            "report.extensions",
            [("number", 10), ("name", 24), *((k, 12) for k in EXTENSION_COUNTS)],
            (
                [e["number"], e["name"], *(e[k] for k in EXTENSION_COUNTS)]
                for e in report.extensions
            ),
        )
        book.sheet(
            "report.queues",
            [("number", 10), ("name", 24), *((k, 14) for k in QUEUE_COUNTS)],
            ([q["number"], q["name"], *(q[k] for k in QUEUE_COUNTS)] for q in report.queues),
        )
        book.sheet(
            "report.members",
            [("queue", 10), ("number", 10), ("name", 24), *((k, 14) for k in MEMBER_COLUMNS)],
            (
                [queue, m["number"], m["name"], *(m[k] for k in MEMBER_COLUMNS)]
                for queue, rows in members.items()
                for m in rows
            ),
        )
        excel_charts.add(charts, report, days, trends, rates)
        if survey["since"]:  # never switched on: nothing about it
            excel_charts.add_survey(charts, report, survey)
        charts.finish()

    return _file(language, fill)
