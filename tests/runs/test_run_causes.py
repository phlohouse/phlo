"""Failed runs grouped by what broke, and a run's log line by line."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from phlo.runs import journal, now, recorder, services
from phlo.runs.causes import reason_for
from phlo.runs.index import RunIndex
from phlo.runs.lines import tree_lines
from phlo.runs.tree import Cause, build_run_tree

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 22, 20, 30, tzinfo=UTC)


def _cause(message: str, error_type: str | None = None, **more: Any) -> Cause:
    return Cause(
        step="s", stage=more.pop("stage", None), error_type=error_type, message=message, **more
    )


def _at(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _event(name: str, run: str, asset: str, at: datetime = NOW, **more: Any) -> dict[str, Any]:
    failed = more.get("outcome") == "failure"
    return {
        "event_id": f"{run}-{name}-{asset}-{at.timestamp()}-{len(str(more))}",
        "event": name,
        "outcome": "success",
        "severity": "error" if failed else "info",
        "started_at": _at(at),
        "observed_at": _at(at),
        "duration_ms": 1000,
        "attributes": {},
        "error": None,
        "correlation": {"run_id": run, "span_id": f"{run}-{name}-{asset}", "asset_key": asset},
        **more,
    }


def _failed(run: str, asset: str, message: str, at: datetime = NOW) -> list[dict[str, Any]]:
    error = {"message": message, "exception_type": "ConnectionError"}
    bad: dict[str, Any] = {"outcome": "failure", "error": error}
    return [
        _event("pipeline.step", run, asset, at, **bad),
        _event("pipeline.run", run, asset, at, **bad),
    ]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / ".phlo").mkdir()
    found = journal.journal_root(tmp_path)
    assert found is not None
    return found


def _write(root: Path, *events: dict[str, Any], session: str = "t") -> None:
    drain = journal.RunJournalDrain(root, session=session)
    drain.emit_raw([json.dumps(event).encode() for event in events])
    drain.close()


# -- one reason, however it is said ---------------------------------------------------------------


@pytest.mark.parametrize(
    "said",
    [
        "HTTPConnectionPool(host='shop-db', port=5432): Max retries exceeded with url: /orders",
        "HTTPConnectionPool(host='shop-db', port=5432): Max retries exceeded with url: /refunds",
        'could not translate host name "shop-db" to address: Name or service not known',
        'connection to server at "shop-db", port 5432 failed: Connection refused',
        "cannot connect to postgresql://user:secret@shop-db:5432/shop",
    ],
)
def test_a_source_that_is_down_is_one_reason_whatever_each_client_says(said: str) -> None:
    reason = reason_for(_cause(said), ["raw/orders"])
    assert (reason.kind, reason.subject) == ("unreachable", "shop-db")
    assert reason.title == "shop-db did not answer"
    assert reason.id == reason_for(_cause("shop-db:5432 connection timed out")).id


def test_two_sources_that_are_down_are_two_reasons() -> None:
    said = "HTTPConnectionPool(host='{}', port=80): Max retries exceeded"
    assert reason_for(_cause(said.format("a-api"))).id != reason_for(_cause(said.format("b"))).id


@pytest.mark.parametrize(
    ("said", "column"),
    [
        ("Pandera contract validation failed: column clicks is missing (1)", "clicks"),
        ("Column 'clicks' cannot be resolved", "clicks"),
        ('column "clicks" does not exist', "clicks"),
        ("no such column: clicks", "clicks"),
        ('Binder Error: Table "s" does not have a column named "clicks"', "clicks"),
    ],
)
def test_a_missing_column_is_named(said: str, column: str) -> None:
    reason = reason_for(_cause(said, "SchemaError"))
    assert (reason.kind, reason.subject) == ("column", column)
    assert reason.title == f"The column {column} is missing"


@pytest.mark.parametrize(
    "said",
    [
        """Database Error in model stg_orders (models/silver/stg_orders.sql)
  SomeUserError(type=USER_ERROR, name=NOT_FOUND, message="line 10:28: Table 'raw.orders' does not exist", id=1)
  compiled code at /app/target/run/stg_orders.sql""",
        'relation "raw.orders" does not exist',
        """line 10:28: Table '"lake_try-1".raw.orders' does not exist""",
        "Catalog Error: Table with name raw.orders does not exist!",
        "no such table: raw.orders",
        "NoSuchTableError: Table does not exist: raw.orders",
    ],
)
def test_a_missing_table_is_named(said: str) -> None:
    reason = reason_for(_cause(said))
    assert (reason.kind, reason.subject) == ("table", "raw.orders")
    assert reason.title == "The table raw.orders is not there"
    assert reason.detail in said


def test_a_missing_column_of_a_table_is_not_a_missing_table() -> None:
    reason = reason_for(_cause('column "amount" of relation "orders" does not exist'))
    assert (reason.kind, reason.subject) == ("column", "amount")


def test_a_first_line_that_only_says_where_is_not_the_title() -> None:
    reason = reason_for(
        _cause(
            "Database Error in model orders (models/orders.sql)\n"
            "  SomeUserError(type=USER_ERROR, message=\"line 1:8: mismatched input 'form'\", id=1)"
        )
    )
    assert (reason.kind, reason.file) == ("code", "models/orders.sql")
    assert (reason.error_type, reason.title) == ("SomeUserError", "mismatched input 'form'")


def test_a_failed_check_is_titled_by_what_it_found() -> None:
    reason = reason_for(
        _cause(
            "Pandera contract validation failed: 1 of 40 rows failed: amount is below 0 (1) "
            "(not retried: the same input fails the same way on every attempt)",
            "PanderaContractValidationError",
        )
    )
    assert (reason.kind, reason.title) == ("check", "1 of 40 rows failed: amount is below 0")


def test_the_type_in_front_of_a_message_is_not_part_of_the_title() -> None:
    reason = reason_for(
        _cause("dbt.errors.CompilationError: orders has no ref", file="models/a.sql")
    )
    assert (reason.error_type, reason.title) == ("CompilationError", "orders has no ref")
    assert (reason.kind, reason.subject) == ("code", "models/a.sql")


def test_names_and_numbers_that_differ_between_tables_do_not_split_a_reason() -> None:
    one = reason_for(_cause("load of dlt_orders failed after 31 rows"), ["raw/dlt_orders"])
    two = reason_for(_cause("load of dlt_refunds failed after 7 rows"), ["raw/dlt_refunds"])
    assert one.id == two.id
    assert one.id != reason_for(_cause("disk is full"), ["raw/dlt_orders"]).id


# -- the index of recent runs ---------------------------------------------------------------------


def test_the_index_groups_runs_and_reads_only_what_was_added(root: Path) -> None:
    said = "HTTPConnectionPool(host='shop-db', port=5432): Max retries exceeded with url: /{}"
    _write(root, *_failed("r1", "raw/orders", said.format("orders")))
    index = RunIndex(root)
    since = NOW - timedelta(hours=24)
    first = index.runs(since, now=NOW)
    assert list(first) == ["r1"]
    _write(root, *_failed("r2", "raw/refunds", said.format("refunds")), session="later")
    both = index.runs(since, now=NOW)
    assert both["r1"] is first["r1"]
    ids = {reason.id for record in both.values() for reason in record.reasons.values()}
    assert len(ids) == 1
    assert index.runs(NOW + timedelta(hours=1), now=NOW) == {}
    assert [line.source for line in index.lines(since, now=NOW)] == ["raw/orders", "raw/refunds"]


def test_the_index_says_how_many_rows_each_table_was_given(root: Path) -> None:
    def went(asset: str, **attributes: Any) -> list[dict[str, Any]]:
        return [
            _event("asset.materialize", "r1", asset, attributes=attributes),
            _event("pipeline.step", "r1", asset),
        ]

    _write(root, *went("raw/orders", rows_out=539), *went("raw/refunds"))
    [record] = RunIndex(root).runs(NOW - timedelta(hours=24), now=NOW).values()
    assert {table.asset: table.rows for table in record.tables} == {
        "raw/orders": 539,
        "raw/refunds": None,
    }


def test_the_index_counts_how_the_checks_of_each_table_went_last(root: Path) -> None:
    def check(name: str, passed: bool, asset: str = "orders") -> dict[str, Any]:
        return _event(
            "quality.check", "r1", asset, attributes={"check_name": name, "passed": passed}
        )

    _write(
        root,
        _event("pipeline.step", "r1", "orders"),
        _event("pipeline.step", "r1", "customers"),
        check("id_is_unique", False),
        check("amount_is_known", True),
        check("day_is_known", False),
        # It ran again and passed.
        check("id_is_unique", True),
    )

    [record] = RunIndex(root).runs(NOW - timedelta(hours=24), now=NOW).values()
    tables = {table.asset: table for table in record.tables}
    assert (tables["orders"].checks_passed, tables["orders"].checks_failed) == (2, 1)
    assert (tables["customers"].checks_passed, tables["customers"].checks_failed) == (0, 0)


def test_a_line_still_being_written_is_read_once_it_is_whole(root: Path) -> None:
    index = RunIndex(root)
    [step, run] = _failed("r1", "raw/orders", "boom")
    _write(root, step)
    [path] = journal.files(root, since_day="2026-12-01")
    whole = json.dumps(run).encode() + b"\n"
    with path.open("ab") as handle:
        handle.write(whole[:40])
        handle.flush()
        index.runs(NOW - timedelta(hours=24), now=NOW)
        handle.write(whole[40:])
    assert index.runs(NOW - timedelta(hours=24), now=NOW)["r1"].status == "failed"
    assert len(index.events("r1")) == 2


def test_a_run_that_was_over_is_read_whole_from_every_file_with_more_of_it(root: Path) -> None:
    """Two processes added to a settled run between two reads of the journal."""
    said = [_failed("r1", f"raw/{name}", "boom")[0] for name in ("orders", "refunds", "stock")]
    index, since, later = RunIndex(root), NOW - timedelta(hours=24), NOW + timedelta(hours=3)
    _write(root, said[0])
    index.runs(since, now=later)
    assert "r1" in index._settled
    _write(root, said[1], session="second")
    _write(root, said[2], session="third")
    index.runs(since, now=NOW)
    assert len(index._events["r1"]) == len(index.events("r1")) == 3


def test_a_run_that_went_silent_ends_without_anything_new_in_its_journal(root: Path) -> None:
    index, since = RunIndex(root), NOW - timedelta(hours=24)
    _write(root, _failed("r1", "raw/orders", "boom")[0])
    [record] = index.runs(since, now=NOW).values()
    assert record.status == "running", "its other steps may still come"
    [record] = index.runs(since, now=NOW + timedelta(minutes=2)).values()
    assert record.status == "failed"


# -- the lines of a run ---------------------------------------------------------------------------


def _log(message: str, at: datetime, **attributes: Any) -> dict[str, Any]:
    return _event(
        "application.log",
        "r1",
        "raw/orders",
        at,
        duration_ms=None,
        severity=attributes.get("level", "info"),
        attributes={"message": message, "level": "info", **attributes},
    )


def test_lines_are_words_in_the_order_they_were_written() -> None:
    check = {"check_name": "contract", "passed": False}
    events = [
        _log("asking for orders", NOW),
        _log("asset_error_not_retried", NOW + timedelta(seconds=1), logger="phlo_dagster.adapter"),
        _log("dlt_shop_orders", NOW + timedelta(seconds=2), logger="my_loads"),
        _log("resolved", NOW + timedelta(seconds=3), kept="on_failure"),
        # The step and the orchestrator each report the same check.
        *(
            _event(
                "quality.check",
                "r1",
                "raw/orders",
                NOW + timedelta(seconds=second),
                outcome="failure",
                duration_ms=None,
                attributes=check,
            )
            for second in (4, 5)
        ),
        *_failed("r1", "raw/orders", "first line\nsecond line", NOW + timedelta(seconds=6)),
    ]
    lines = tree_lines(build_run_tree("r1", events))
    said = [(line.level, line.text) for line in lines]
    assert said[:5] == [
        ("info", "asking for orders"),
        ("info", "asset error not retried"),
        ("info", "dlt_shop_orders"),
        ("debug", "resolved"),
        ("error", "check contract failed"),
    ]
    failure = lines[5]
    assert failure.level == "error"
    assert "first line" in failure.text and "second line" not in failure.text
    assert failure.detail is not None and "second line" in failure.detail
    assert sum(text == "check contract failed" for _, text in said) == 1


# -- services, read where there is no container runtime -------------------------------------------


def _service(service: str, action: str, at: datetime, **more: Any) -> dict[str, Any]:
    return {
        "event_id": f"{service}-{action}-{at.timestamp()}",
        "event": services.EVENT,
        "outcome": "success",
        "observed_at": _at(at),
        "correlation": {},
        "attributes": {"service": service, "action": action, "at": _at(at), **more},
    }


@pytest.mark.parametrize(
    ("minutes_ago", "said"),
    [
        (1, "keeps stopping, 6 times now: exited with code 1"),
        (40, "exited with code 1, 6 times, and came back"),
    ],
)
def test_a_container_reads_the_services_from_what_the_recorder_saw(
    root: Path, monkeypatch: pytest.MonkeyPatch, minutes_ago: int, said: str
) -> None:
    monkeypatch.setattr(services, "_project", lambda: None)
    monkeypatch.setattr(now, "runs_in_container", lambda: True)
    last = NOW - timedelta(minutes=minutes_ago)
    falls = [last - timedelta(seconds=30 * index) for index in range(6)]
    _write(
        root,
        *(_service("superset", "died", at, exit_code=1) for at in falls),
        *(_service("superset", "started", at + timedelta(seconds=1)) for at in falls),
        session="services",
    )
    state = {
        "project": "shop",
        "services_at": _at(NOW),
        "services": [
            {"service": "superset", "state": "running", "detail": None},
            {"service": "trino", "state": "healthy", "detail": None},
        ],
    }
    (root.parent / "recorder.json").write_text(json.dumps(state))
    assert recorder.recorded_services(root) is not None
    view = now.build_view(root, now=NOW, window=timedelta(hours=6))
    assert [(item.kind, item.subject, item.text) for item in view.unusual] == [
        ("down", "superset", said)
    ]


def test_a_bad_row_is_a_reason_of_its_own_table() -> None:
    message = (
        "orders_13.csv, row 15: country is empty. There are 2 more like it. Nothing was saved."
    )
    reason = reason_for(_cause(message, "CsvTableError"), ["dlt_orders"])

    assert (reason.kind, reason.subject) == ("row", "orders_13.csv, row 15")
    assert reason.title == "country is empty in orders_13.csv, row 15"
    later = _cause(message.replace("row 15", "row 9"), "CsvTableError")
    assert reason_for(later, ["dlt_orders"]).id == reason.id
    assert reason_for(later, ["dlt_refunds"]).id != reason.id
    another = _cause(message.replace("orders_13", "orders_14"), "CsvTableError")
    assert reason_for(another, ["dlt_orders"]).id != reason.id


@pytest.mark.parametrize(
    ("message", "subject", "title"),
    [
        (
            "Unexpected columns for raw.orders: ['channel']; use schema_policy='additive'",
            "channel",
            "The source has a new column, channel",
        ),
        (
            "Unexpected columns for raw.orders: ['channel', 'shop']; use schema_policy='additive'",
            "channel, shop",
            "The source has new columns: channel, shop",
        ),
        (
            "Schema change rejected for raw.orders (on_schema_change='freeze'): Can't add table "
            "column `channel` to table `orders` because `columns` are frozen. Nothing was written.",
            "channel",
            "The source has a new column, channel",
        ),
        (
            "Schema change rejected for raw.orders (on_schema_change='freeze'): "
            "new column `channel`. Nothing was written.",
            "channel",
            "The source has a new column, channel",
        ),
    ],
)
def test_a_new_column_is_named(message, subject, title) -> None:
    reason = reason_for(_cause(message, "ValueError"), ["dlt_orders"])
    assert (reason.kind, reason.subject, reason.title) == ("new_column", subject, title)
    # Each table has its own schema to put it in.
    assert reason_for(_cause(message, "ValueError"), ["dlt_refunds"]).id != reason.id


def test_a_title_leaves_out_why_it_was_not_tried_again() -> None:
    message = (
        "The rows of raw.orders cannot be kept; opt into 'drop_extra' "
        "(not retried: the same input fails the same way on every attempt)"
    )
    title = reason_for(_cause(message, "SchemaError"), ["dlt_orders"]).title
    assert title.endswith("'drop_extra'")
    plain = reason_for(_cause("it broke (not retried: same input)", "ValueError"), []).title
    assert plain == "it broke"


def test_a_file_that_is_missing_each_day_is_one_reason() -> None:
    said = "[Errno 2] No such file or directory: 'source/payments/2026-12-{}.csv'"
    said += " (not retried: the same input gives the same error)"
    reason = reason_for(_cause(said.format(20), "FileNotFoundError"), ["dlt_payments"])
    assert (reason.kind, reason.subject) == ("file", "source/payments/2026-12-20.csv")
    assert reason.title == "The file source/payments/2026-12-20.csv is not there"
    assert reason.id == reason_for(_cause(said.format(21), "FileNotFoundError")).id
    other = _cause("No such file or directory: 'source/orders/2026-12-20.csv'")
    assert reason.id != reason_for(other).id
