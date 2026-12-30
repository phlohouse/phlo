"""How the operations that phlo recorded are read: their state, their filters and their run's logs."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import HTTPException

from phlo_api.observatory_api import observatory
from phlo_api.observatory_api.observatory_models import ObservatoryHealth, ObservatoryOperation

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, observatory_loaders) -> Path:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    observatory_loaders(capability_registry=None)
    return tmp_path.resolve()


def report(project: Path, name: str, content: Any) -> None:
    folder = project / ".phlo" / "wap-reports"
    folder.mkdir(parents=True, exist_ok=True)
    text = content if isinstance(content, str) else json.dumps(content)
    (folder / f"{name}.json").write_text(text)


@pytest.mark.parametrize(
    ("status", "name", "state", "health"),
    [
        ("promoted", "WAP publish", "succeeded", "ok"),
        ("cleanup_complete", "WAP lifecycle", "succeeded", "ok"),
        ("failed", "WAP lifecycle", "failed", "error"),
        ("cancelled", "WAP lifecycle", "failed", "error"),
        ("promotion_blocked", "WAP lifecycle", "failed", "error"),
        ("merge_failed", "WAP lifecycle", "failed", "error"),
        ("launched", "WAP lifecycle", "running", "warning"),
    ],
)
def test_the_state_of_a_staged_run(project, status, name, state, health):
    report(
        project,
        "a",
        {
            "run_id": "r1",
            "branch": "pipeline-r1",
            "status": status,
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:01:00Z",
            "password": "x",
        },
    )
    (operation,) = observatory._load_operations()
    assert (operation.id, operation.kind, operation.name) == ("wap:r1", "wap", name)
    assert (operation.status, operation.health.state) == (state, health)
    assert operation.health.message == status.replace("_", " ")
    assert (operation.target.kind, operation.target.id, operation.target.label) == (
        "branch",
        "pipeline-r1",
        "pipeline-r1",
    )
    assert operation.started_at == "2026-01-01T00:00:00Z"
    assert operation.completed_at == "2026-01-01T00:01:00Z"
    assert operation.metadata["run_id"] == "r1"
    assert "password" not in operation.metadata


def test_reports_that_say_little_or_nothing(project):
    report(project, "bare", {"created_at": 7, "updated_at": None})
    report(project, "broken", "{")
    report(project, "list", [])
    (operation,) = observatory._load_operations()
    assert operation.id == "wap:bare"
    assert (operation.status, operation.target.id) == ("running", "unknown")
    assert (operation.started_at, operation.completed_at) == (None, None)


@dataclass
class Status:
    operation: str | None
    namespace: str | None = "sales"
    ref: str | None = "main"
    status: str = "succeeded"
    completed_at: Any = None
    duration_seconds: float | None = 1.5


def provider(load: Any) -> SimpleNamespace:
    return SimpleNamespace(provider=SimpleNamespace(load_maintenance_status=load))


def test_the_upkeep_of_each_table_store_is_an_operation(project, observatory_loaders):
    done = datetime(2026, 1, 1, tzinfo=UTC)
    first = [Status("expire", completed_at=done), Status(None, None, None, "failed")]

    def broken() -> None:
        raise RuntimeError("no answer")

    specs = [
        SimpleNamespace(),
        SimpleNamespace(provider=SimpleNamespace()),
        provider(broken),
        provider(SimpleNamespace),
        provider(lambda: SimpleNamespace(operations=first)),
    ]
    asked: list[str] = []

    class Registry:
        def list(self, kind: str) -> list[Any]:
            asked.append(kind)
            return specs

    observatory_loaders(capability_registry=Registry())
    found = {operation.id: operation for operation in observatory._load_operations()}
    assert asked == ["maintenance_read_model"]
    assert set(found) == {"expire:sales:main", "operation:default:main"}
    right, wrong = found["expire:sales:main"], found["operation:default:main"]
    assert (right.name, right.kind, right.status) == ("expire", "maintenance", "succeeded")
    assert (right.health.state, right.duration_seconds) == ("ok", 1.5)
    assert right.completed_at == "2026-01-01T00:00:00+00:00"
    assert (right.target.kind, right.target.id) == ("branch", "main")
    assert (wrong.status, wrong.health.state, wrong.completed_at) == ("unknown", "unknown", None)


def operation(name: str, **more: Any) -> ObservatoryOperation:
    values = {"id": name, "name": name, "kind": "wap", "status": "failed"}
    return ObservatoryOperation(**(values | {"health": ObservatoryHealth(state="ok")} | more))


ALL = [
    operation("a", kind="Maintenance", status="succeeded"),
    operation("b", metadata={"table": "Orders"}),
    operation("c"),
]


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ({}, "abc"),
        ({"status": " FAILED "}, "bc"),
        ({"kind": "maintenance"}, "a"),
        ({"q": " orders "}, "b"),
        ({"status": "failed", "q": "orders"}, "b"),
        ({"status": "failed", "kind": "maintenance"}, ""),
        ({"limit": 2}, "ab"),
        ({"status": "failed", "limit": 1}, "b"),
    ],
)
def test_operations_are_filtered(asked, found):
    assert "".join(item.id for item in observatory._filter_operations(ALL, **asked)) == found


def write_log(project: Path, name: str, *lines: Any) -> None:
    folder = project / ".phlo" / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    text = "".join(f"{json.dumps(line) if isinstance(line, dict) else line}\n" for line in lines)
    (folder / name).write_text(text)


def test_an_operation_comes_with_the_log_of_its_run(project):
    """No line said which operation it was about, so an agent always got an empty list."""
    report(project, "a", {"run_id": "r1", "branch": "b", "status": "failed"})
    write_log(
        project,
        "one.log",
        {"timestamp": "1", "event": "started", "run_id": "r1", "level": "INFO", "logger": "phlo.x"},
        {"timestamp": "3", "event": "other", "run_id": "r2"},
        {"timestamp": "5", "message": "failed", "logical_run_id": "r1", "api_key": "x"},
        "a line of plain text",
    )
    write_log(project, "two.log", {"timestamp": "4", "event": "checked", "trace_id": "r1"})
    detail = observatory._load_operation_detail("wap:r1")
    assert [(event.timestamp, event.message) for event in detail.logs] == [
        ("5", "failed"),
        ("4", "checked"),
        ("1", "started"),
    ]
    last = detail.logs[-1]
    assert (last.level, last.source, last.id) == ("info", "phlo.x", "phlo:one.log:1")
    assert "api_key" not in detail.logs[0].metadata
    assert [ref.id for ref in detail.related] == ["b"]
    (action,) = detail.actions
    assert (action.id, action.kind) == ("wap:r1:open-target", "operation.open_target")
    assert action.enabled and not action.requires_confirmation


def test_an_operation_without_a_run_has_no_log(project, observatory_loaders):
    write_log(project, "one.log", {"timestamp": "1", "event": "started"}, {"run_id": ""})
    observatory_loaders(operations=[operation("a"), operation("b", metadata={"run_id": ""})])
    for name in "ab":
        detail = observatory._load_operation_detail(name)
        assert (detail.logs, detail.related, detail.actions) == ([], [], [])
    with pytest.raises(HTTPException) as missing:
        observatory._load_operation_detail("c")
    assert (missing.value.status_code, missing.value.detail) == (404, "operation not found: c")


def test_the_traces_of_an_operation_count_and_the_newest_lines_come_first(
    project, observatory_loaders, monkeypatch
):
    observatory_loaders(operations=[operation("a", metadata={"trace_ids": ["t1", "t2"]})])
    lines = [{"timestamp": f"{n:04}", "event": f"e{n}", "trace_id": "t2"} for n in range(120)]
    write_log(project, "one.log", *lines)
    found = [event.message for event in observatory._load_operation_detail("a").logs]
    assert found == [f"e{n}" for n in range(119, 19, -1)]
    monkeypatch.setattr(observatory, "LOG_EVENTS_SCANNED", 3)
    assert len(observatory._load_operation_detail("a").logs) == 3


def test_the_definitions_of_a_project_are_loaded_once_each_and_a_broken_one_leaves_nothing(
    project, monkeypatch
):
    monkeypatch.setattr(sys, "path", list(sys.path))
    observatory._import_project_pipelines(project)
    folder = project / "domains"
    (folder / "sales").mkdir(parents=True)
    for name in ("good", "sales/deep", "_private", "sales/__init__"):
        (folder / f"{name}.py").write_text("import builtins\nvalue = __name__\n")
    (folder / "broken.py").write_text("raise RuntimeError('no')\n")
    before = set(sys.modules)
    try:
        observatory._import_project_pipelines(project)
        prefix = "phlo_observatory_observatory_pipeline_"
        assert set(sys.modules) - before == {f"{prefix}good", f"{prefix}sales_deep"}
        assert sys.modules[f"{prefix}good"].value == f"{prefix}good"
        observatory._import_project_pipelines(project)
        assert sys.path.count(str(project)) == 1
    finally:
        for name in set(sys.modules) - before:
            del sys.modules[name]


@pytest.mark.parametrize("size", [1, 7, 64])
def test_long_logs_are_read_backwards_whatever_the_size_of_a_step(project, monkeypatch, size):
    write_log(project, "one.log", *(f"line {n} " + "é" * n for n in range(30)))
    path = project / ".phlo" / "logs" / "one.log"
    expected = path.read_text().splitlines()[::-1]
    monkeypatch.setattr(observatory, "LOG_TAIL_CHUNK_BYTES", size)
    found = list(observatory._iter_reverse_log_lines(path))
    assert [text for _, text in found] == expected
    raw = path.read_bytes()
    for name, text in found:
        assert raw[int(name.removeprefix("byte-")) :].startswith(text.encode())
    assert list(observatory._iter_reverse_log_lines(path.with_name("gone.log"))) == []


def test_a_line_that_is_too_long_is_cut_and_says_so(project, monkeypatch):
    monkeypatch.setattr(observatory, "LOG_TAIL_CHUNK_BYTES", 8)
    monkeypatch.setattr(observatory, "MAX_LOG_EVENT_BYTES", 20)
    write_log(project, "one.log", "y" * 50, "short", "x" * 20, "z" * 21, "end")
    path = project / ".phlo" / "logs" / "one.log"
    mark = observatory.TRUNCATED_LOG_EVENT_MARKER
    texts = [text for _, text in observatory._iter_reverse_log_lines(path)]
    assert texts == ["end", "z" * 20 + mark, "x" * 20, "short", "y" * 20 + mark]
