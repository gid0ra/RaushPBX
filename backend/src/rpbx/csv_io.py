"""Parse and validate extension CSV files; render CSV exports."""

import csv
import io
from collections.abc import Iterable
from dataclasses import dataclass, field

from rpbx.errors import AppError
from rpbx.extensions import (
    validate_call_waiting,
    validate_department,
    validate_display_name,
    validate_number,
    validate_sip_password,
)

COLUMNS = ["number", "display_name", "password", "enabled", "call_waiting", "department"]
REQUIRED = {"number", "display_name"}
MAX_ROWS = 2000
MAX_BYTES = 1_000_000
TRUE = {"", "1", "true", "yes", "y", "on"}
FALSE = {"0", "false", "no", "n", "off"}
# Cells starting with these are run as formulas by spreadsheet apps (CSV injection).
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


@dataclass
class RowError:
    row: int  # 1-based data row number (header is row 0)
    field: str
    code: str
    message: str


@dataclass
class ParsedRow:
    row: int
    number: str
    display_name: str
    password: str | None
    enabled: bool
    call_waiting: str = "default"
    department: str = ""


@dataclass
class ParseResult:
    rows: list[ParsedRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


def decode(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise AppError(413, "csv.too_large", f"File is larger than {MAX_BYTES // 1000} KB")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError(422, "csv.invalid_encoding", "File must be UTF-8 encoded") from exc


def parse(text: str, ext_min: int, ext_max: int) -> ParseResult:
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = REQUIRED - set(header)
    if missing:
        raise AppError(
            422,
            "csv.missing_columns",
            f"Missing column(s): {', '.join(sorted(missing))}. Expected: {', '.join(COLUMNS)}",
        )
    reader.fieldnames = header

    result = ParseResult()
    seen: dict[str, int] = {}
    for i, raw in enumerate(reader, start=1):
        if i > MAX_ROWS:
            raise AppError(422, "csv.too_many_rows", f"At most {MAX_ROWS} rows per file")
        values = {k: (v or "").strip() for k, v in raw.items() if k}
        if not any(values.values()):
            continue  # ignore blank lines
        row_errors: list[RowError] = []

        def check(field_name: str, fn, value):
            try:
                return fn(value)
            except AppError as exc:
                row_errors.append(RowError(i, field_name, exc.code, exc.message))  # noqa: B023
                return None

        number = check("number", lambda v: validate_number(v, ext_min, ext_max), values["number"])
        name = check("display_name", validate_display_name, values["display_name"])
        password = values.get("password") or None
        if password:
            check("password", validate_sip_password, password)
        enabled_raw = values.get("enabled", "").lower()
        if enabled_raw not in TRUE | FALSE:
            row_errors.append(
                RowError(i, "enabled", "csv.invalid_boolean", "enabled must be true or false")
            )
        # Older files do not have this column, nor the next one.
        waiting = check(
            "call_waiting", validate_call_waiting, values.get("call_waiting") or "default"
        )
        department = check("department", validate_department, values.get("department", ""))
        if number and number in seen:
            row_errors.append(
                RowError(
                    i,
                    "number",
                    "extension.duplicate_in_file",
                    f"Extension {number} also appears in row {seen[number]}",
                )
            )
        if number:
            seen.setdefault(number, i)

        if row_errors:
            result.errors.extend(row_errors)
        else:
            result.rows.append(
                ParsedRow(
                    i,
                    number,  # type: ignore[arg-type]
                    name,  # type: ignore[arg-type]
                    password,
                    enabled_raw not in FALSE,
                    waiting,  # type: ignore[arg-type]
                    department,  # type: ignore[arg-type]
                )
            )
    return result


def safe_cell(value: str) -> str:
    return "'" + value if value.startswith(FORMULA_PREFIXES) else value


def render(rows: Iterable[list[str]], header: list[str]) -> str:
    out = io.StringIO()
    out.write("\ufeff")  # BOM so spreadsheet apps detect UTF-8 (Persian names)
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows([[safe_cell(c) for c in row] for row in rows])
    return out.getvalue()


TEMPLATE = render(
    [
        ["1001", "Reception", "", "true", "default", ""],
        ["1002", "Anna", "", "true", "default", "Sales"],
    ],
    COLUMNS,
)
