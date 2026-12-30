"""The edges of small rules in core: the limit itself, an empty value, the second of two."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import click
import pytest
import sqlglot
import yaml

from phlo import row_counts
from phlo.ai_functions import rewrite
from phlo.backup.errors import BackupError
from phlo.backup.tables import check_known
from phlo.capabilities.telemetry import TelemetryRecorder
from phlo.cli.commands.services.ports import _get_runtime_host_port
from phlo.cli.commands.services.tools import _state
from phlo.cli.commands.storage_use_catalogue import _what_goes
from phlo.cli.contract import _json_selected
from phlo.cli.main import _render_next_steps
from phlo.config.migrations import ConfigMigration
from phlo.config.yaml_blocks import render_changes
from phlo.exports import _output_paths
from phlo.helpers.tables import table_exists
from phlo.hooks.events import TelemetryEvent
from phlo.infrastructure.container_activity import _event_time
from phlo.operations.csv_table import _number
from phlo.orchestrators.wap.launch import WapStatus, _validate_report_receipts
from phlo.plugins.compose import secret_env
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.run_evidence import store
from phlo.run_evidence.models import RunCatalogChange
from phlo.runs.diff import Change, _outside
from phlo.runs.journal import RunJournalDrain
from phlo.runs.normal import Seen
from phlo.sql_portability import _type_issues
from phlo.timezones import check_timezone
from phlo.upgrade import engine as upgrade
from phlo.yaml_edit import YamlNotEditable, add


def test_a_backup_is_asked_only_for_tables_that_it_has(tmp_path) -> None:
    manifest = {"tables": ["raw.orders"]}
    check_known(tmp_path, {}, ["raw.gone"])  # An older backup does not say.
    check_known(tmp_path, manifest, ["raw.orders"])
    with pytest.raises(BackupError, match=r"has no table raw\.gone\. .*phlo backup tables"):
        check_known(tmp_path, manifest, ["raw.orders", "raw.gone"])


def test_telemetry_starts_a_new_file_at_its_limit_and_not_before(tmp_path) -> None:
    path = tmp_path / "telemetry.jsonl"
    path.write_text("x" * 99)
    recorder = TelemetryRecorder(path, max_bytes=100)
    recorder._rotate_if_needed()
    assert [item.name for item in tmp_path.iterdir()] == ["telemetry.jsonl"]

    path.write_text("x" * 100)
    recorder.record(TelemetryEvent(event_type="telemetry.metric", name="rows", value=1))
    [old] = [item for item in tmp_path.iterdir() if item != path]
    assert old.read_text() == "x" * 100
    assert path.read_text().count("\n") == 1


@pytest.mark.parametrize(
    ("container_port", "host_port", "expected"),
    [
        ("8080/tcp", "18080", 18080),
        ("8080", 18080, 18080),
        ("9090/tcp", "18080", None),
        ("8080/tcp", "", None),
        ("8080/tcp", "a-b", None),
    ],
)
def test_the_port_that_a_running_container_has(container_port, host_port, expected) -> None:
    running = {"api": {"ports": [{"container_port": container_port, "host_port": host_port}]}}
    assert _get_runtime_host_port(running, "api", 8080) == expected
    assert _get_runtime_host_port(running, "other", 8080) is None


@pytest.mark.parametrize(
    ("facts", "said"),
    [
        ({"no_use": "It needs a lake."}, "not here"),
        ({}, ""),
        ({"added": True, "no_use": "It needs a lake."}, "stopped"),
        ({"added": True, "only_package": True}, "added"),
        ({"added": True, "running": True}, "running"),
        ({"added": True, "running": True, "failing": True}, "failing"),
        ({"added": True}, "stopped"),
    ],
)
def test_the_state_of_a_tool(facts, said) -> None:
    blank = dict.fromkeys(["no_use", "added", "only_package", "failing", "running"])
    assert _state(SimpleNamespace(**blank | facts)) == said


@pytest.mark.parametrize("share", [True, False])
def test_what_a_move_to_motherduck_says(share) -> None:
    service = SimpleNamespace(title="MotherDuck", changes=())
    to = SimpleNamespace(share_files=share)
    moves = SimpleNamespace(source="catalog.duckdb", target="md:shop")
    stays = SimpleNamespace(source="md:shop", target="md:shop")
    assert "goes from catalog.duckdb to md:shop. MotherDuck gets the names" in _what_goes(
        service, to, moves
    )
    assert ("bucket's keys" in _what_goes(service, to, moves)) is share
    assert _what_goes(service, to, stays) == (
        "phlo uses the new token for md:shop, and MotherDuck "
        + ("gets the bucket's keys again." if share else "gets no keys of the bucket.")
    )
    assert "MotherDuck loses the bucket's keys" in _what_goes(service, None, moves)


def test_only_the_json_option_of_the_command_itself_asks_for_json() -> None:
    flag = click.Option(["--json", "as_json"], is_flag=True)
    choice = click.Option(["--json", "form"], flag_value="json")

    def selected(option: click.Option | None, **params: Any) -> bool:
        return _json_selected(option, SimpleNamespace(params=params))

    assert selected(flag, as_json=True)
    assert not selected(flag, as_json=False)
    assert selected(choice, form="json")
    assert not selected(choice, form="table")
    assert not selected(flag, other=True)
    assert not selected(None, as_json=True)


def test_a_change_of_the_project_files_is_shown_as_a_diff() -> None:
    change = SimpleNamespace(
        path="phlo.yaml", before="version: 1\nname: a\n", after="version: 2\nname: a\n"
    )
    plan = ConfigMigration(1, 2, changes=[change])
    assert plan.pending
    assert not ConfigMigration(2, 2).pending
    assert plan.diff().splitlines() == [
        "--- phlo.yaml",
        "+++ phlo.yaml (migrated)",
        "@@ -1,2 +1,2 @@",
        "-version: 1",
        "+version: 2",
        " name: a",
    ]


def test_items_that_stay_in_a_list_keep_their_comments() -> None:
    text = "top: 1\nchecks:\n- name: a  # first\n# about b\n- name: b\n- name: c\n"
    changed = render_changes(
        text, {"top": 1, "checks": [{"name": "b"}, {"name": "c"}, {"name": "d"}]}
    )
    assert changed == "top: 1\nchecks:\n# about b\n- name: b\n- name: c\n- name: d\n"


def test_nested_keys_at_the_indent_of_their_parent_are_written_again() -> None:
    text = "a:\n  b: 1  # why b\n  c: 2\nd: 3\n"
    changed = render_changes(text, {"a": {"b": 1, "c": 5}, "d": 3})
    assert changed == "a:\n  b: 1  # why b\n  c: 5\nd: 3\n"
    assert yaml.safe_load(changed) == {"a": {"b": 1, "c": 5}, "d": 3}


@pytest.mark.parametrize(
    ("outputs", "problem"),
    [
        ({}, "at least one"),
        ({"": "a.csv"}, "at least one"),
        ({"a": "/a.csv"}, "relative"),
        ({"a": "../a.csv"}, "relative"),
        ({"a": "."}, "relative"),
        ({"a": "manifest.json"}, "reserved"),
        ({"a": "same.csv", "b": "same.csv"}, "distinct"),
    ],
)
def test_an_export_that_cannot_write_its_files(outputs, problem) -> None:
    with pytest.raises(ValueError, match=problem):
        _output_paths(outputs)
    assert list(_output_paths({"a": "a.csv", "b": "in/a.csv"})) == ["a", "b"]


def test_a_store_that_cannot_look_has_no_table() -> None:
    def gone(_: str) -> None:
        raise KeyError("gone")

    assert table_exists("raw.a", table_store=SimpleNamespace(load_table=gone)) is False
    assert table_exists("raw.a", table_store=SimpleNamespace(load_table=str)) is True
    assert table_exists("raw.a", table_store=SimpleNamespace(other=1)) is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"timeNano": 1_000_000_000, "time": 5}, "1970-01-01T00:00:01"),
        ({"timeNano": 1, "time": 5}, "1970-01-01T00:00:00"),
        ({"timeNano": 0, "time": 1}, "1970-01-01T00:00:01"),
        ({"time": 0, "Time": "2026-01-02T03:04:05Z"}, "2026-01-02T03:04:05"),
        ({"Time": "yesterday"}, ""),
        ({}, ""),
    ],
)
def test_when_a_container_event_happened(raw, expected) -> None:
    said = _event_time(raw)
    assert said.startswith(expected)
    assert bool(said) is bool(expected)


def test_how_numbers_read_in_a_message() -> None:
    assert [_number(value) for value in (1000, 2.0, 1234.5, -3)] == ["1,000", "2", "1,234.5", "-3"]


def test_what_a_published_launch_may_no_longer_say() -> None:
    merged = {"merge_state": "merged", "release_id": "r1", "source_deleted": True}
    _validate_report_receipts(merged, {"status": "promoted", "release_id": "r1"})
    for update in (
        {"merge_state": "merge_failed"},
        {"release_id": "r2"},
        {"status": WapStatus.PUBLICATION_FAILED},
        {"status": WapStatus.BLOCKED},
        {"status": WapStatus.FAILED},
        {"status": WapStatus.CANCELLED},
        {"source_deleted": False},
    ):
        with pytest.raises(ValueError):
            _validate_report_receipts(merged, update)
    _validate_report_receipts({"merge_state": "merge_started"}, {"status": WapStatus.FAILED})


@pytest.mark.parametrize("as_list", [True, False])
def test_an_empty_value_as_windows_writes_it_is_left_out(as_list) -> None:
    given = {"KEY": "${KEY:-}", "SET": "${SET:-}", "PLAIN": "x", "OTHER": "${KEY:-a}"}
    config: dict[str, Any] = {
        "environment": [f"{name}={value}" for name, value in given.items()] if as_list else given
    }
    if as_list:
        config["environment"].append("BARE")
    ComposeGenerator._remove_windows_quoted_empty_environment_values(
        ComposeGenerator.__new__(ComposeGenerator), config, {"KEY": '""', "SET": "1"}
    )
    left = [str(entry).split("=", 1)[0] for entry in config["environment"]]
    assert left == ["SET", "PLAIN", "OTHER", *(["BARE"] if as_list else [])]


def test_how_far_a_number_is_outside_its_usual_range() -> None:
    assert _outside("rows", 5, [1, 10]) is None
    assert _outside("rows", 40, [10, 20]) == 2
    assert _outside("rows", 5, [10, 20]) == 2
    assert _outside("rows", 5, [0, 0]) == float("inf")
    change = Change("orders", "rows", now="40", was="20", ratio=2)
    assert change.to_dict() == {
        "title": "orders",
        "measure": "rows",
        "now": "40",
        "was": "20",
        "ratio": 2,
    }


def test_the_columns_of_a_source_are_looked_up_by_its_schema() -> None:
    sql = "select placed_at + 1 as next from {{ source('raw', 'orders') }}"
    options: dict[str, Any] = {"source": "m.sql", "read": "duckdb", "write": "trino"}
    found = _type_issues(sql, columns={"raw.orders": {"placed_at": "date"}}, **options)
    other = _type_issues(sql, columns={"else.orders": {"placed_at": "date"}}, **options)
    assert found
    assert not other


def test_a_wrong_time_zone_is_answered_with_at_most_three_like_it() -> None:
    assert check_timezone("Europe/Paris") == "Europe/Paris"
    with pytest.raises(ValueError, match="did you mean Europe/London") as wrong:
        check_timezone("europe/london")
    assert str(wrong.value).count(" or ") == 2
    with pytest.raises(ValueError, match="such as Europe/Paris"):
        check_timezone("qqqqqq")


class _Stack:
    def __init__(self, *codes: int) -> None:
        self.codes = list(codes)
        self.ran: list[Any] = []

    def run_oneoff(self, service: str, argv: Any, profiles: Any) -> SimpleNamespace:
        self.ran.append(tuple(argv))
        return SimpleNamespace(returncode=self.codes.pop(0), tail=lambda: "its last words")


def _migrate(*codes: int, check: bool = True) -> tuple[Any, list[Any]]:
    stack = _Stack(*codes)
    migration = SimpleNamespace(
        id="m1", description="d", service="api", check=("check",) if check else None, apply=("do",)
    )
    ctx = SimpleNamespace(stack=stack, report=lambda _: None)
    return upgrade._run_migration(ctx, migration, ()), stack.ran


def test_a_migration_runs_only_where_its_check_asks_for_it() -> None:
    outcome, ran = _migrate(0)
    assert (outcome["outcome"], ran) == ("already compatible", [("check",)])
    outcome, ran = _migrate(1, 0, 0)
    assert ran == [("check",), ("do",), ("check",)]
    assert outcome["id"] == "m1"
    _, ran = _migrate(0, check=False)
    assert ran == [("do",)]


@pytest.mark.parametrize(
    ("codes", "problem"),
    [
        ((2,), "checking migration m1 failed"),
        ((1, 3), r"failed \(exit 3\)"),
        ((1, 0, 1), "still fails"),
    ],
)
def test_a_migration_that_fails_stops_the_upgrade(codes, problem) -> None:
    with pytest.raises(upgrade.UpgradeError, match=problem):
        _migrate(*codes)


def test_an_item_is_added_only_to_a_list_with_a_line_for_each() -> None:
    assert yaml.safe_load(add("a:\n- x: 1\n", ["a"], {"x": 2})) == {"a": [{"x": 1}, {"x": 2}]}
    assert yaml.safe_load(add("b: 1\n", ["a"], {"x": 2})) == {"b": 1, "a": [{"x": 2}]}
    for text in ("a: [{x: 1}]\n", "a: []\n", "a: 1\n"):
        with pytest.raises(YamlNotEditable, match="line for each item"):
            add(text, ["a"], {"x": 2})


def test_an_ai_function_works_in_a_select_and_nowhere_else() -> None:
    def place(sql: str) -> Any:
        tree = sqlglot.parse_one(sql, read="duckdb")
        call = next(tree.find_all(sqlglot.exp.Anonymous))
        return rewrite._place(SimpleNamespace(node=call))

    place("select ai_summary(a) from t")
    place("select a from t where ai_summary(a) = 'x'")
    for sql, problem in (
        ("select 1 from t join u on ai_summary(t.a) = u.a", "join's ON or in FROM"),
        ("select 1 union select 2 order by ai_summary('a')", "inside a SELECT"),
    ):
        with pytest.raises(rewrite.ReadOnlyQueryInvalid, match=problem):
            place(sql)


def test_the_first_steps_name_the_code_server_only_with_dagster() -> None:
    template = SimpleNamespace(
        metadata=SimpleNamespace(
            next_steps=["phlo services init", "phlo services start", "restart dagster-code"]
        )
    )
    assert _render_next_steps(template, "dagster", "lake") == [
        "uv sync",
        "uv run phlo services init",
        "uv run phlo services start",
        "uv run phlo doctor",
        "uv run restart dagster-code",
    ]
    assert "uv run restart dagster-code" not in _render_next_steps(template, "airflow", "lake")


def test_a_reader_sees_a_journal_that_was_flushed_and_not_closed(tmp_path) -> None:
    drain = RunJournalDrain(tmp_path, session="services")
    drain.emit_raw([b"{}"])
    assert drain._fh is not None
    drain._fh.write(b"half")
    (written,) = tmp_path.rglob("*.jsonl")
    assert written.read_bytes() == b"{}\n"
    drain.flush()
    assert written.read_bytes() == b"{}\nhalf"
    drain.close()


def test_how_the_usual_time_between_two_lines_moves() -> None:
    seen = Seen(count=5, every=10.0, spread=0.0)
    seen.space(-1.0)
    assert (seen.every, seen.spread) == (10.0, 0.0)
    seen.space(0.0)
    assert (seen.every, seen.spread) == (9.0, 1.0)
    # One long silence counts as five times the usual at most.
    seen = Seen(count=5, every=10.0, spread=0.0)
    seen.space(10_000.0)
    assert (seen.every, seen.spread) == (14.0, 4.0)
    first = Seen(count=1)
    first.space(7.0)
    assert (first.every, first.spread) == (7.0, 0.0)


def test_rows_are_not_counted_without_a_query_engine(monkeypatch) -> None:
    monkeypatch.setattr(row_counts, "resolve_capability", lambda *args, **kwargs: None)
    assert row_counts.rows_after_load(SimpleNamespace(), "silver.orders") is None


def test_the_checksum_of_an_older_record_leaves_newer_fields_out() -> None:
    change = RunCatalogChange("shop", "run-1", "change-1", "merge")
    payload = store._catalog_checksum_payload(change)
    assert payload["operation"] == "merge"
    assert not {"catalog_change_id", "resource_ref", "quality_decision_id"} & set(payload)
    decided = RunCatalogChange("shop", "run-1", "change-1", "merge", quality_decision_id="q")
    assert store._catalog_checksum_payload(decided)["quality_decision_id"] == "q"


def test_a_command_with_credentials_needs_a_command(monkeypatch) -> None:
    ran: list[tuple] = []
    monkeypatch.setattr("os.execv", lambda *args: ran.append(args))
    with pytest.raises(SystemExit, match="usage"):
        secret_env.main([])
    monkeypatch.setattr("sys.argv", ["secret_env", "psql", "-c", "select 1"])
    secret_env.main()
    wrapped = secret_env.with_secret_env(["psql", "-c", "select 1"])
    assert ran == [("/bin/sh", wrapped)]
    assert wrapped[-3:] == ["psql", "-c", "select 1"]
