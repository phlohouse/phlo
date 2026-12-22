"""``phlo migrate history``: loads and evidence travel as files in the project."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo.capabilities.load_history import AssetLoad
from phlo.cli.commands import exports
from phlo.cli.commands.migrate import migrate_group
from phlo.exceptions import PhloConfigError
from phlo.operations.run_history import history_dir, restore_history, save_history
from phlo.run_evidence import PipelineRun, default_run_evidence_store

AT = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
LOADS = [AssetLoad("orders", "2026-01-01", AT, "run-a"), AssetLoad("revenue", None, AT)]


class Orchestrator:
    """Holds loads in memory, like an adapter would in its own database."""

    def __init__(self, name: str, loads=()) -> None:
        self.metadata = SimpleNamespace(name=name)
        self.loads = {(load.asset, load.partition): load for load in loads}

    def list_loads(self):
        return list(self.loads.values())

    def accept_loads(self, loads):
        new = [load for load in loads if (load.asset, load.partition) not in self.loads]
        self.loads.update({(load.asset, load.partition): load for load in new})
        return len(new)


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """A project with an old and a new orchestrator."""
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_RUN_EVIDENCE_DB_URL", raising=False)
    adapters = {
        "old": Orchestrator("old", LOADS),
        "new": Orchestrator("new"),
        "plain": SimpleNamespace(metadata=SimpleNamespace(name="plain")),
    }
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda name=None: adapters[name or "new"],
    )
    return adapters


def test_history_moves_once_and_unchanged(installed):
    with default_run_evidence_store() as store:
        store.append_pipeline_run(PipelineRun(project_id="shop", run_id="run-a"))
    saved = save_history("old")
    assert (saved.assets, saved.loads, saved.runs) == (2, 2, 1)

    first = restore_history("new")
    assert (first.loads, first.new_loads) == (2, 2)
    assert installed["new"].list_loads() == LOADS
    second = restore_history("new")
    assert (second.loads, second.new_loads, second.new_records) == (2, 0, 0)


def test_a_failed_save_keeps_the_one_before(installed, monkeypatch):
    save_history("old")
    before = (history_dir() / "loads.json").read_text(encoding="utf-8")

    def broken(*_args, **_kwargs):
        raise RuntimeError("store is gone")

    monkeypatch.setattr("phlo.run_evidence.transfer.copy_run_evidence", broken)
    with pytest.raises(RuntimeError):
        save_history("old")
    assert (history_dir() / "loads.json").read_text(encoding="utf-8") == before
    assert [path.name for path in history_dir().parent.iterdir()] == ["history"]


def test_history_of_another_project_or_format_is_refused(installed):
    save_history("old")
    file = history_dir() / "loads.json"
    payload = json.loads(file.read_text(encoding="utf-8"))
    for change in ({"project": "other"}, {"format": 99}, {"loads": [{"asset": "orders"}]}):
        file.write_text(json.dumps({**payload, **change}), encoding="utf-8")
        with pytest.raises(PhloConfigError, match="cannot be used"):
            restore_history("new")
    assert installed["new"].list_loads() == []


def test_nothing_saved_and_an_orchestrator_without_history_are_errors(installed):
    with pytest.raises(PhloConfigError, match="No saved history"):
        restore_history("new")
    with pytest.raises(PhloConfigError, match="cannot hand over"):
        save_history("plain")


def test_the_command_runs_beside_the_orchestrator_unless_local(installed, monkeypatch):
    asked = []

    def in_container(child, *, orchestrator=None):
        asked.append((child, orchestrator))
        return 0

    monkeypatch.setattr(exports, "run_in_orchestrator", in_container)
    runner = CliRunner()
    assert runner.invoke(migrate_group, ["history", "save", "--orchestrator", "old"]).exit_code == 0
    assert asked == [
        (["phlo", "migrate", "history", "save", "--local", "--orchestrator", "old"], "old")
    ]
    assert not history_dir().exists()

    result = runner.invoke(
        migrate_group, ["history", "save", "--local", "--orchestrator", "old", "--json"]
    )
    assert result.exit_code == 0, result.output
    assert '"loads": 2' in result.output
    assert len(asked) == 1
