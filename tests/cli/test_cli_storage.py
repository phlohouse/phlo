"""`phlo storage` measures and tidies tables where the project's work runs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from click.testing import CliRunner

import phlo.cli.commands.storage as storage
from phlo.capabilities.interfaces import FilesHome, TableNameTaken
from phlo.exceptions import PhloConfigError

TABLE = {
    "table": "raw.orders",
    "bytes": 2_200_000,
    "files": 24,
    "old_bytes": 3_600_000,
    "small_files": True,
}
LAKE = {"tables": [TABLE], "loose_bytes": 0, "problems": [], "problem": None}
PLACES = {
    "disk": {"total_bytes": 2_000_000_000, "free_bytes": 1_000_000_000},
    "places": [
        {"title": "Container images", "bytes": 5_000, "unused_bytes": 10, "command": "prune"}
    ],
    "problems": [],
}


@pytest.fixture(autouse=True)
def _project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(storage, "_load_project", lambda: None)
    monkeypatch.setattr(storage, "_places", lambda: PLACES)


def _container(monkeypatch: pytest.MonkeyPatch, answer: str, code: int = 0) -> list[list[str]]:
    """The orchestrator has a container, which answers this."""
    ran: list[list[str]] = []

    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        ran.append(command)
        return subprocess.CompletedProcess(command, code, answer, "")

    monkeypatch.setattr(
        "phlo.cli.commands.in_service.orchestrator_command", lambda child: list(child)
    )
    monkeypatch.setattr(storage, "subprocess", SimpleNamespace(run=run))
    return ran


def _here(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("phlo.cli.commands.in_service.orchestrator_command", lambda _child: None)


def test_the_tables_are_measured_in_the_container(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _container(monkeypatch, json.dumps({"data": {"lake": LAKE}}))
    result = CliRunner().invoke(storage.storage_group, ["show"])
    assert result.exit_code == 0, result.output
    assert "1.0 GB free of 2.0 GB" in result.output
    assert "raw.orders  2.2 MB     24  3.6 MB        many small files" in result.output
    assert "Container images  5.0 KB  10 B    prune" in result.output
    assert ran == [["phlo", "storage", "show", "--local", "--keep-days", "7", "--json"]]


def test_a_stopped_lakehouse_still_shows_the_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    _container(monkeypatch, "", code=1)
    result = CliRunner().invoke(storage.storage_group, ["show", "--json"])
    data = json.loads(result.output)["data"]
    assert "is not running" in data["lake"]["problem"]
    assert data["disk"] == PLACES["disk"]


def test_a_store_that_cannot_say_is_told_and_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _here(monkeypatch)

    def refuse(_days: int) -> dict[str, Any]:
        raise PhloConfigError(message="The table store shelf cannot say")

    monkeypatch.setattr("phlo.storage.lake.lake_report", refuse)
    result = CliRunner().invoke(storage.storage_group, ["show"])
    assert (result.exit_code, "shelf cannot say" in result.output) == (0, True)


def test_a_store_that_can_move_its_files_says_where_they_are(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Shelf:
        def files_home(self) -> FilesHome:
            return FilesHome("s3://lake/shop/", "https://nas:9000", in_project=False)

        def plan_files_move(self, bucket: Any) -> Any:
            raise AssertionError

    _container(monkeypatch, json.dumps({"data": {"lake": LAKE}}))
    monkeypatch.setattr(
        "phlo.capabilities.resolver.resolve_capability",
        lambda _kind: SimpleNamespace(name="shelf", provider=Shelf()),
    )
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    data = json.loads(CliRunner().invoke(storage.storage_group, ["show", "--json"]).output)["data"]
    assert data["home"] == {
        "place": "s3://lake/shop/ at https://nas:9000",
        "url": "s3://lake/shop/",
        "in_project": False,
    }
    result = CliRunner().invoke(storage.storage_group, ["show"])
    assert "  Table files   s3://lake/shop/ at https://nas:9000" in result.output


def _tidied(status: str, *notes: str) -> dict[str, Any]:
    row = {"table": "raw.orders", "files_before": 24, "files_after": 1, "old_bytes_removed": 0}
    return {"check": False, "tables": [{**row, "status": status, "notes": notes}]}


def test_tidying_here_says_how_many_files_are_left(monkeypatch: pytest.MonkeyPatch) -> None:
    _here(monkeypatch)
    monkeypatch.setattr("phlo.storage.lake.tidy_report", lambda *_, **__: _tidied("tidied"))
    result = CliRunner().invoke(storage.storage_group, ["tidy", "raw.orders"])
    assert (result.exit_code, result.output) == (
        0,
        "✓ 1 table tidied\n\n  raw.orders   24 files, now 1\n",
    )


def test_every_table_is_tidied_for_the_days_the_project_says(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _here(monkeypatch)
    monkeypatch.chdir(tmp_path)
    settings = "name: shop\nschedules: {tidy: {cron: 0 4 * * 0, keep_days: 30}}\n"
    (tmp_path / "phlo.yaml").write_text(settings, encoding="utf-8")
    tables: list[dict[str, str]] = []
    asked: list[Any] = []
    monkeypatch.setattr("phlo.storage.lake.lake_report", lambda _days: {"tables": tables})
    monkeypatch.setattr(
        "phlo.storage.lake.tidy_report",
        lambda names, **how: asked.append((names, how["keep_days"])) or _tidied("tidied"),
    )
    empty = CliRunner().invoke(storage.storage_group, ["tidy", "--all"])
    assert (empty.exit_code, asked) == (0, [])
    assert "There are no tables yet" in empty.output
    tables.append({"table": "raw.orders"})
    assert CliRunner().invoke(storage.storage_group, ["tidy", "--all"]).exit_code == 0
    assert asked == [(["raw.orders"], 30)]


@pytest.mark.parametrize("words", [[], ["raw.orders", "--all"]])
def test_tidying_needs_tables_or_all(words: list[str]) -> None:
    result = CliRunner().invoke(storage.storage_group, ["tidy", *words])
    assert result.exit_code != 0
    assert "use --all" in result.output


def test_a_table_that_fails_fails_the_command_and_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    _here(monkeypatch)
    monkeypatch.setattr(
        "phlo.storage.lake.tidy_report", lambda *_, **__: _tidied("failed", "it changed")
    )
    result = CliRunner().invoke(storage.storage_group, ["tidy", "raw.orders", "--json"])
    assert result.exit_code == 1
    assert json.loads(result.output)["errors"] == ["raw.orders: it changed"]


def test_tidying_goes_to_the_container_with_what_was_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _container(monkeypatch, "✓ 1 table tidied\n\n  raw.orders   24 files, now 1\n")
    result = CliRunner().invoke(
        storage.storage_group, ["tidy", "raw.orders", "--keep-days", "30", "--check"]
    )
    assert (result.exit_code, result.output) == (
        0,
        "✓ 1 table tidied\n\n  raw.orders   24 files, now 1\n",
    )
    assert ran[0][2:] == ["tidy", "raw.orders", "--keep-days", "30", "--check", "--local"]


ORDERS = {
    "table": "raw.orders",
    "drop_id": "7",
    "dropped_at": "2026-12-25T13:17:05+00:00",
    "dropped_by": "ada@example.com",
    "kept_until": None,
    "name_taken": True,
}


def test_dropped_tables_are_listed_with_who_dropped_them(monkeypatch: pytest.MonkeyPatch) -> None:
    _here(monkeypatch)
    items = {**ORDERS, "table": "raw.items", "dropped_by": None, "name_taken": False}
    items["kept_until"] = "2026-12-25T13:25:05+00:00"
    monkeypatch.setattr("phlo.storage.dropped.dropped_report", lambda *_, **__: [ORDERS, items])
    result = CliRunner().invoke(storage.storage_group, ["dropped"])
    assert result.exit_code == 0
    assert (
        result.output
        == """\
Table       Dropped           By               Kept until        Note
raw.orders  2026-12-25 13:17  ada@example.com  -                 there is a table of that name again
raw.items   2026-12-25 13:17  -                2026-12-25 13:25  -

  phlo storage undrop <table>   bring one back
"""
    )
    monkeypatch.setattr("phlo.storage.dropped.dropped_report", lambda *_, **__: [])
    result = CliRunner().invoke(storage.storage_group, ["dropped", "--days", "3"])
    assert result.output == "No table was dropped in the last 3 days.\n"


@pytest.mark.parametrize(
    ("problem", "said"),
    [
        (TableNameTaken("It is taken."), "phlo storage undrop raw.orders --as raw.orders_before"),
        (LookupError("There is no such table."), "phlo storage dropped"),
        (PermissionError("Main is protected."), "✗ Main is protected"),
        (PhloConfigError(message="The shelf cannot."), "✗ The shelf cannot"),
    ],
)
def test_a_table_that_cannot_come_back_says_what_to_do(
    monkeypatch: pytest.MonkeyPatch, problem: Exception, said: str
) -> None:
    _here(monkeypatch)

    def refuse(*_: Any, **__: Any) -> str:
        raise problem

    monkeypatch.setattr("phlo.storage.dropped.undrop", refuse)
    result = CliRunner().invoke(storage.storage_group, ["undrop", "raw.orders"])
    assert (result.exit_code, said in result.output) == (1, True), result.output


def test_undrop_says_the_name_and_goes_to_the_container(monkeypatch: pytest.MonkeyPatch) -> None:
    _here(monkeypatch)
    monkeypatch.setattr("phlo.storage.dropped.undrop", lambda *_, as_name, ref: as_name)
    result = CliRunner().invoke(
        storage.storage_group, ["undrop", "raw.orders", "--as", "raw.old", "--json"]
    )
    assert json.loads(result.output)["data"] == {"message": "raw.old is back.", "table": "raw.old"}

    ran = _container(monkeypatch, "raw.old is back.\n")
    result = CliRunner().invoke(
        storage.storage_group, ["undrop", "raw.orders", "--as", "raw.old", "--ref", "dev"]
    )
    assert result.output == "raw.old is back.\n"
    assert ran[0][2:] == ["undrop", "raw.orders", "--as", "raw.old", "--ref", "dev", "--local"]


def test_a_stack_without_containers_works_in_this_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: an orchestrator's usual service name sent the command to a container."""
    from phlo.cli.commands.in_service import orchestrator_command

    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    monkeypatch.chdir(tmp_path)
    assert orchestrator_command(["phlo", "storage", "show"]) is None


@pytest.fixture
def clearing(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """What the container runtime was asked to delete; it refuses a volume that is in use."""
    ran: list[list[str]] = []

    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        ran.append(command)
        failed = "in-use" in command[-1]
        return subprocess.CompletedProcess(
            command, int(failed), "Total: 1 GB\n", "volume is in use"
        )

    places = [
        {"id": "computer:images", "title": "Container images", "runs": "docker image prune --all"},
        {"id": "leftover:old", "title": "old", "runs": "docker volume rm shop_old"},
        {"id": "leftover:in-use", "title": "in-use", "runs": "docker volume rm in-use"},
        {"id": "service:postgres", "title": "postgres", "runs": None},
    ]
    monkeypatch.setattr(storage, "_places", lambda: {**PLACES, "places": places})
    monkeypatch.setattr(storage.subprocess, "run", run)
    return ran


def _clear(*words: str, **how: Any) -> Any:
    return CliRunner().invoke(storage.storage_group, ["clear", *words], **how)


def test_clearing_deletes_the_place_and_nothing_asks_twice(clearing: list[list[str]]) -> None:
    assert "✓ Container images deleted" in _clear("computer:images", "--yes").output
    assert json.loads(_clear("leftover:old", "--yes", "--json").output)["data"]["place"]
    assert clearing == [
        ["docker", "image", "prune", "--all", "--force"],
        ["docker", "volume", "rm", "shop_old"],
    ]


@pytest.mark.parametrize("place", ["service:postgres", "leftover:nothing"])
def test_only_what_nothing_uses_is_cleared(clearing: list[list[str]], place: str) -> None:
    result = _clear(place, "--yes")
    assert (result.exit_code, "nothing to delete" in result.output) == (1, True)
    assert not clearing


@pytest.mark.parametrize("options", [[], ["--json"]])
def test_a_script_must_approve_clearing(clearing: list[list[str]], options: list[str]) -> None:
    result = _clear("leftover:old", *options, input="y\n")
    assert (result.exit_code, "--yes" in result.output) == (2, True)
    assert not clearing


def test_clearing_asks_first_and_says_why_it_failed(
    clearing: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo.cli.output.is_interactive", lambda: True)
    assert _clear("leftover:old", input="n\n").exit_code == 130
    assert not clearing
    failed = _clear("leftover:in-use", "--yes")
    assert (failed.exit_code, "volume is in use" in failed.output) == (1, True)


def test_a_stopped_service_says_how_to_start_it(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped = subprocess.CompletedProcess([], 1, "", 'service "dagster" is not running\n')
    monkeypatch.setattr(
        "phlo.cli.commands.in_service.orchestrator_command", lambda child: list(child)
    )
    monkeypatch.setattr(storage.subprocess, "run", lambda *_, **__: stopped)
    result = CliRunner().invoke(storage.storage_group, ["dropped"])
    assert result.exit_code == 1
    assert "phlo services start" in result.output


def test_a_worker_that_is_a_process_gets_the_command_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: with ``--native`` the command looked for the worker's container."""
    from phlo.cli.commands import as_process, in_service
    from phlo.orchestrators import selection

    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / ".phlo" / "native-processes.json").write_text(
        json.dumps({"worker": {"pid": os.getpid()}})
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        selection,
        "get_active_orchestrator",
        lambda: SimpleNamespace(exec_service_name=lambda: "worker"),
    )
    command = in_service.orchestrator_command(["phlo", "storage", "show"])
    assert command == as_process.command_as("worker", ["phlo", "storage", "show"])


def test_a_command_as_a_process_gets_what_the_service_gets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.cli.commands import as_process
    from phlo.cli.commands.services import processes
    from phlo.plugins.discovery.services import ServiceDiscovery

    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    service = SimpleNamespace(
        name="worker",
        dev={"command": ["phlo", "worker"], "environment": {"KIND": "worker"}},
    )
    monkeypatch.setattr(ServiceDiscovery, "discover", lambda _self: {"worker": service})
    monkeypatch.setattr(
        processes, "native_service_values", lambda _root: lambda name: {"PASSWORD": f"{name}-1"}
    )
    script = (
        "import os, pathlib, sys;"
        "pathlib.Path('seen').write_text(os.environ['KIND'] + ' ' + os.environ['PASSWORD']);"
        "sys.exit(3)"
    )
    assert as_process.main("worker", [sys.executable, "-c", script]) == 3
    assert (tmp_path / "seen").read_text() == "worker worker-1"
