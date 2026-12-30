"""A table made from CSV files: what phlo works out, asks, checks and refuses."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from phlo.operations.csv_table import (
    CsvTable,
    CsvTableError,
    contract_path,
    contract_text,
    files_late,
    read_contract,
    read_csv_table,
    row_digest,
    rows_to_load,
    suggest_checks,
    suggest_columns,
)
from phlo.operations.csv_upload import parse_csv

if TYPE_CHECKING:
    from pathlib import Path


def _columns(text: str):
    header, rows, errors = parse_csv(text.encode())
    assert errors == []
    return suggest_columns(header, rows)


def _spec(**changes) -> CsvTable:
    values = {
        "table": "orders",
        "folder": "inbox/orders",
        "columns": [
            {"name": "order_id", "from": "Order ID", "type": "integer", "unique": True},
            {"name": "country", "from": "country", "type": "string", "required": True},
            {"name": "amount", "from": "amount", "type": "number", "minimum": 0},
            {"name": "day", "from": "day", "type": "date", "dates": "day_first"},
        ],
        "left_out": ["coupon"],
    }
    return CsvTable.model_validate({**values, **changes})


def _put(root: Path, name: str, *rows: str) -> None:
    folder = root / "inbox/orders"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text("Order ID,country,amount,day,coupon\n" + "\n".join(rows) + "\n")


def test_each_column_gets_a_type_every_value_fits() -> None:
    columns, questions = _columns(
        "Order ID,phone,price,paid,when,note,big\n"
        "1,07700900123,10.5,true,2026-12-01,a,12345678901234567890\n"
        "2,07700900124,3,FALSE,2026-12-02,,1\n"
    )
    assert [(column.name, column.type) for column in columns] == [
        ("order_id", "integer"),
        # A leading zero is lost in a number, and a long number loses its last digits.
        ("phone", "string"),
        ("price", "number"),
        ("paid", "boolean"),
        ("when", "date"),
        ("note", "string"),
        ("big", "string"),
    ]
    assert questions == []


def test_a_date_that_reads_two_ways_is_asked_about_with_the_likelier_reading() -> None:
    columns, questions = _columns("day\n02/02/2026\n03/02/2026\n09/02/2026\n")
    (question,) = questions
    # 2 February is the same both ways, so it would not make a question.
    assert question.example == "03/02/2026"
    assert (question.day_first, question.month_first) == ("2026-02-03", "2026-03-02")
    assert question.likely == columns[0].dates == "day_first"
    assert _columns("day\n12/01/2026\n12/02/2026\n")[1][0].likely == "month_first"


def test_one_telling_date_settles_the_order_and_two_that_disagree_stay_text() -> None:
    columns, questions = _columns("day\n03/12/2026\n13/12/2026\n")
    assert (columns[0].dates, questions) == ("day_first", [])
    assert _columns("day\n13/12/2026\n12/13/2026\n")[0][0].type == "string"


def test_an_empty_column_is_asked_about() -> None:
    _, questions = _columns("id,coupon\n1,\n2,\n")
    assert [(item.kind, item.column) for item in questions] == [("empty_column", "coupon")]


def test_empty_lines_at_the_end_are_fine_and_in_the_middle_are_not() -> None:
    assert parse_csv(b"a,b\n1,2\n\n\n") == (["a", "b"], [["1", "2"]], [])
    assert parse_csv(b"a,b\n1,2\n\n3,4\n")[2] == ["Row 3 is empty."]


def test_the_description_is_readable_and_reads_back_the_same(tmp_path) -> None:
    text = contract_text(_spec())
    path = tmp_path / "orders.yml"
    path.write_text(text)
    assert read_contract(path) == _spec()
    # Only what someone chose is written.
    assert "schedule" not in text and "maximum" not in text and "minimum: 0\n" in text


def test_every_file_is_read_and_each_row_says_where_it_came_from(tmp_path) -> None:
    _put(tmp_path, "a.csv", "1,GB,10,02/12/2026,", "2,US,3.5,03/12/2026,")
    _put(tmp_path, "b.csv", "3,DE,1,04/12/2026,")
    rows = rows_to_load(tmp_path, _spec())
    assert [row["source_row"] for row in rows] == ["a.csv:2", "a.csv:3", "b.csv:2"]
    assert rows[0]["day"].isoformat() == "2026-12-02"
    assert set(rows[0]) == {"order_id", "country", "amount", "day", "source_row"}


def test_a_bad_row_stops_the_load_and_is_named(tmp_path) -> None:
    _put(tmp_path, "a.csv", "1,GB,10,02/12/2026,")
    _put(tmp_path, "b.csv", "2,,64.20,13/12/2026,", "1,US,-4,14/12/2026,", "x,US,1,15/12/2026,")
    contents = read_csv_table(tmp_path, _spec())
    assert [(item.file, item.row, item.column, item.rule) for item in contents.problems] == [
        ("b.csv", 2, "country", "required"),
        ("b.csv", 3, "order_id", "unique"),
        ("b.csv", 3, "amount", "minimum"),
        ("b.csv", 4, "order_id", "type"),
    ]
    assert contents.problems[0].values["amount"] == "64.20"
    assert "also on row 2 of a.csv" in contents.problems[1].message
    assert len(contents.bad_rows) == 3 and len(contents.rows) == 1
    with pytest.raises(CsvTableError) as error:
        rows_to_load(tmp_path, _spec())
    assert str(error.value) == (
        "b.csv, row 2: country is empty. There are 3 more like it. Nothing was saved."
    )


def test_a_row_set_aside_counts_again_once_it_is_corrected(tmp_path) -> None:
    _put(tmp_path, "a.csv", "1,GB,10,02/12/2026,", "2,,5,02/12/2026,")
    aside = [{"file": "a.csv", "row": 3, "digest": row_digest(["2", "", "5", "02/12/2026", ""])}]
    spec = _spec(set_aside=aside)
    contents = read_csv_table(tmp_path, spec)
    assert (len(contents.rows), contents.set_aside, contents.problem_count) == (1, 1, 0)
    _put(tmp_path, "a.csv", "1,GB,10,02/12/2026,", "2,FR,5,02/12/2026,")
    assert len(rows_to_load(tmp_path, spec)) == 2


def test_a_file_with_other_columns_says_which(tmp_path) -> None:
    folder = tmp_path / "inbox/orders"
    folder.mkdir(parents=True)
    (folder / "a.csv").write_text("Order ID,amount,day,colour\n1,2,02/12/2026,red\n")
    contents = read_csv_table(tmp_path, _spec())
    assert [item.message for item in contents.problems] == [
        "The file has no column called country."
    ]
    assert contents.files[0].new_columns == ("colour",)


def test_the_folder_stays_inside_the_project(tmp_path) -> None:
    root = tmp_path / "project"
    outside = tmp_path / "secret.csv"
    outside.write_text("Order ID,country,amount,day,coupon\n")
    for folder in ("../", "/etc"):
        with pytest.raises(ValueError, match="outside the project"):
            read_csv_table(root, _spec(folder=folder))
    (root / "inbox/orders").mkdir(parents=True)
    (root / "inbox/orders/a.csv").symlink_to(outside)
    with pytest.raises(ValueError, match="points outside"):
        read_csv_table(root, _spec())


def test_checks_are_suggested_from_what_is_true_today(tmp_path) -> None:
    _put(
        tmp_path,
        "a.csv",
        *(f"{n},{'GB' if n % 2 else 'US'},{n * 9.97:.2f},02/12/2026," for n in range(1, 31)),
    )
    ideas = suggest_checks(_spec(), rows_to_load(tmp_path, _spec()))
    assert [(idea.column, idea.rule, idea.value, idea.worth_it) for idea in ideas] == [
        ("order_id", "unique", None, True),
        ("country", "required", None, True),
        ("amount", "required", None, True),
        ("amount", "minimum", 0, True),
        ("day", "required", None, True),
        ("country", "one_of", ["GB", "US"], False),
        ("amount", "maximum", 500, False),
    ]
    assert ideas[-1].seen == 299.1


@pytest.mark.parametrize(
    "column",
    [
        {"type": "string", "minimum": 0},
        {"type": "integer", "one_of": ["1"]},
        {"type": "number", "minimum": 5, "maximum": 1},
        {"type": "date"},
        {"type": "string", "name": "_dlt_id"},
        {"type": "string", "name": "source_row"},
    ],
)
def test_a_description_that_makes_no_sense_is_refused(column) -> None:
    with pytest.raises(ValidationError):
        _spec(columns=[{"name": "a", "from": "a", **column}])


def test_an_empty_folder_does_not_empty_the_table(tmp_path) -> None:
    (tmp_path / "inbox/orders").mkdir(parents=True)
    with pytest.raises(CsvTableError, match="no rows to load. Nothing was saved"):
        rows_to_load(tmp_path, _spec())


def test_files_are_late_only_when_someone_expects_them(tmp_path) -> None:
    _put(tmp_path, "one.csv", "1,GB,5,01/02/2026,")
    saved = tmp_path / "inbox/orders/one.csv"
    now = datetime.fromtimestamp(saved.stat().st_mtime, UTC) + timedelta(hours=25)
    assert files_late(tmp_path, _spec(), now) is None
    assert files_late(tmp_path, _spec(expect_within_hours=48), now) is None
    late = files_late(tmp_path, _spec(expect_within_hours=24), now)
    assert late is not None
    assert late.has_files and now - late.since == timedelta(hours=25)


def test_a_table_without_files_is_late_from_when_it_was_described(tmp_path) -> None:
    contract = tmp_path / contract_path("orders")
    contract.parent.mkdir(parents=True)
    contract.write_text(contract_text(_spec(expect_within_hours=1)))
    late = files_late(tmp_path, read_contract(contract), datetime.now(UTC) + timedelta(hours=2))
    assert late is not None and not late.has_files
