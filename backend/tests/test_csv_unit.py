import pytest

from rpbx import csv_io
from rpbx.errors import AppError


def parse(text):
    return csv_io.parse(text, 1000, 1999)


def test_template_parses_cleanly():
    result = parse(csv_io.decode(csv_io.TEMPLATE.encode("utf-8")))
    assert result.errors == []
    assert [r.number for r in result.rows] == ["1001", "1002"]


def test_valid_rows_bom_and_persian():
    data = "\ufeffnumber,display_name,password,enabled\n1001,پذیرش,,\n1002,Sales,Abcdefgh12345678,false\n"
    result = parse(csv_io.decode(data.encode("utf-8")))
    assert result.errors == []
    assert result.rows[0].display_name == "پذیرش" and result.rows[0].enabled is True
    assert result.rows[1].password == "Abcdefgh12345678" and result.rows[1].enabled is False


def test_optional_columns_and_header_case():
    result = parse("Number, Display_Name\n1005,X\n")
    assert result.errors == [] and result.rows[0].password is None


def test_row_errors_are_reported_per_row():
    text = 'number,display_name,password,enabled\n1001,OK,,\n999,Low,,\n1003,Bad"Name,,\n1004,X,weak,\n1005,Y,,maybe\n1001,Dup,,\n'
    result = parse(text)
    got = [(e.row, e.field, e.code) for e in result.errors]
    assert got == [
        (2, "number", "extension.out_of_range"),
        (3, "display_name", "extension.invalid_name"),
        (4, "password", "extension.weak_password"),
        (5, "enabled", "csv.invalid_boolean"),
        (6, "number", "extension.duplicate_in_file"),
    ]
    assert [r.number for r in result.rows] == ["1001"]


def test_blank_lines_ignored():
    assert len(parse("number,display_name\n1001,A\n,\n\n1002,B\n").rows) == 2


def test_missing_columns():
    with pytest.raises(AppError) as err:
        parse("num,name\n1001,A\n")
    assert err.value.code == "csv.missing_columns"


def test_too_many_rows():
    text = "number,display_name\n" + "".join(
        f"1{i % 1000:03d},N\n" for i in range(csv_io.MAX_ROWS + 1)
    )
    with pytest.raises(AppError) as err:
        parse(text)
    assert err.value.code == "csv.too_many_rows"


def test_bad_encoding_and_size():
    with pytest.raises(AppError) as err:
        csv_io.decode("number,display_name\n1001,پذیرش\n".encode("utf-16"))
    assert err.value.code == "csv.invalid_encoding"
    with pytest.raises(AppError) as err:
        csv_io.decode(b"x" * (csv_io.MAX_BYTES + 1))
    assert err.value.code == "csv.too_large"


def test_export_neutralises_formulas_and_has_bom():
    out = csv_io.render([["1001", "=HYPERLINK(1)", "", "true"]], csv_io.COLUMNS)
    assert out.startswith("\ufeffnumber,display_name,password,enabled,call_waiting,department\r\n")
    assert "'=HYPERLINK(1)" in out


def test_call_waiting_column():
    head = "number,display_name,call_waiting\n"
    result = csv_io.parse(head + "1001,A,OFF\n1002,B,\n1003,C,on\n", 1000, 1999)
    assert [r.call_waiting for r in result.rows] == ["off", "default", "on"]
    # Files without the column, as made by earlier versions.
    old = csv_io.parse("number,display_name\n1001,A\n", 1000, 1999)
    assert old.rows[0].call_waiting == "default"
    bad = csv_io.parse(head + "1001,A,maybe\n", 1000, 1999)
    assert [(e.field, e.code) for e in bad.errors] == [
        ("call_waiting", "extension.invalid_call_waiting")
    ]


def test_department_column():
    rows = parse("number,display_name,department\n1001,A, Front  desk \n1002,B,\n1003,C,a<b\n")
    assert [r.department for r in rows.rows] == ["Front desk", ""]
    assert [(e.row, e.field, e.code) for e in rows.errors] == [
        (3, "department", "extension.invalid_department")
    ]
    assert parse("number,display_name\n1001,A\n").rows[0].department == ""
