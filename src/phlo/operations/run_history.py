"""Carry a project's run history to another stack (``phlo migrate history``).

``save`` runs where the old stack's history can be read and ``load`` where the
new one's can be written; those are often different machines or containers, so
the history travels as files in the project, under ``.phlo/state/history/``:

* ``loads.json``: which assets and partitions the orchestrator has loaded;
* ``run-evidence.sqlite``: the project's run evidence.

The run journal behind ``phlo logs`` is already files in the project and needs
no copying. No orchestrator is named here: each adapter reads and accepts
loads through :class:`phlo.capabilities.load_history.LoadHistory`.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.load_history import AssetLoad, LoadHistory, NoLoadHistory
from phlo.config.env import resolve_project_root
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Sequence

FORMAT = 1
_LOADS = "loads.json"
_EVIDENCE = "run-evidence.sqlite"


@dataclass(frozen=True, slots=True)
class HistoryReport:
    """What one ``save`` or ``load`` handled; ``new_*`` is what was not there before."""

    orchestrator: str
    assets: int
    loads: int
    new_loads: int
    runs: int
    new_records: int
    path: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "orchestrator": self.orchestrator,
            "assets": self.assets,
            "loads": self.loads,
            "new_loads": self.new_loads,
            "runs": self.runs,
            "new_records": self.new_records,
            "path": self.path,
        }


def history_dir(project_root: Path | None = None) -> Path:
    """Where a saved history is kept."""
    return resolve_project_root(project_root) / ".phlo" / "state" / "history"


def load_history_of(orchestrator: str | None = None) -> tuple[str, LoadHistory]:
    """The name and load history of an installed orchestrator (the project's own by default)."""
    from phlo.orchestrators.selection import get_active_orchestrator

    adapter = get_active_orchestrator(orchestrator)
    name = adapter.metadata.name
    if not isinstance(adapter, LoadHistory):
        raise PhloConfigError(
            message=f"The {name!r} orchestrator cannot hand over or accept its load history",
        )
    return name, adapter


def _project_id() -> str:
    from phlo.capabilities.runtime import configured_project_id

    project_id = configured_project_id()
    if not project_id:
        raise PhloConfigError(message="The project has no name: set `name` in phlo.yaml")
    return project_id


def save_history(orchestrator: str | None = None, *, if_any: bool = False) -> HistoryReport:
    """Write the project's history to its state folder, replacing an earlier save.

    ``if_any`` saves an empty history for an orchestrator that never ran.
    """
    from phlo.run_evidence.store import SQLiteRunEvidenceStore, default_run_evidence_store
    from phlo.run_evidence.transfer import copy_run_evidence

    name, history = load_history_of(orchestrator)
    project_id = _project_id()
    ran = True
    try:
        loads = history.list_loads()
    except NoLoadHistory:
        if not if_any:
            raise
        ran, loads = False, []
    target = history_dir()
    target.parent.mkdir(parents=True, exist_ok=True)
    # Complete before it takes the old save's place, so a failure keeps that one.
    staged = Path(tempfile.mkdtemp(dir=target.parent, prefix=".history-"))
    try:
        with (
            default_run_evidence_store() as source,
            SQLiteRunEvidenceStore(staged / _EVIDENCE) as saved,
        ):
            copied = copy_run_evidence(source, saved, project_id=project_id)
        payload = {
            "format": FORMAT,
            "project": project_id,
            "orchestrator": name,
            "ran": ran,
            "saved_at": datetime.now(UTC).isoformat(),
            "loads": [_to_json(load) for load in loads],
        }
        (staged / _LOADS).write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
        if target.exists():
            shutil.rmtree(target)
        staged.replace(target)
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    return HistoryReport(
        orchestrator=name,
        assets=len({load.asset for load in loads}),
        loads=len(loads),
        new_loads=len(loads),
        runs=copied["pipeline_run"],
        new_records=sum(copied.values()),
        path=str(target),
    )


def restore_history(orchestrator: str | None = None) -> HistoryReport:
    """Give the saved history to the project's orchestrator and run-evidence store.

    What is already there stays, so loading the same history twice adds nothing.
    """
    from phlo.run_evidence.store import SQLiteRunEvidenceStore, default_run_evidence_store
    from phlo.run_evidence.transfer import copy_run_evidence

    path = history_dir()
    project_id = _project_id()
    loads = _read_loads(path, project_id)
    name, history = load_history_of(orchestrator)
    with (
        SQLiteRunEvidenceStore(path / _EVIDENCE) as saved,
        default_run_evidence_store() as target,
    ):
        copied = copy_run_evidence(saved, target, project_id=project_id)
        runs = len(saved.list_runs())
    accepted = history.accept_loads(loads)
    return HistoryReport(
        orchestrator=name,
        assets=len({load.asset for load in loads}),
        loads=len(loads),
        new_loads=accepted,
        runs=runs,
        new_records=sum(copied.values()),
        path=str(path),
    )


def _to_json(load: AssetLoad) -> dict[str, Any]:
    return {
        "asset": load.asset,
        "partition": load.partition,
        "loaded_at": load.loaded_at.astimezone(UTC).isoformat(),
        "run_id": load.run_id,
    }


def _read_loads(path: Path, project_id: str) -> Sequence[AssetLoad]:
    file = path / _LOADS
    if not file.is_file() or not (path / _EVIDENCE).is_file():
        raise PhloConfigError(
            message=f"No saved history in {path}",
            suggestions=["Run `phlo migrate history save` on the stack you are moving from"],
        )
    try:
        payload = json.loads(file.read_text(encoding="utf-8"))
        if payload["format"] != FORMAT:
            raise ValueError(f"format {payload['format']} is not {FORMAT}")
        if payload["project"] != project_id:
            raise ValueError(f"it belongs to project {payload['project']!r}, not {project_id!r}")
        return [
            AssetLoad(
                asset=item["asset"],
                partition=item["partition"],
                loaded_at=datetime.fromisoformat(item["loaded_at"]),
                run_id=item["run_id"],
            )
            for item in payload["loads"]
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise PhloConfigError(
            message=f"The saved history in {path} cannot be used: {exc}",
            suggestions=["Save it again with `phlo migrate history save`"],
        ) from exc
