"""Move a project to another stack, or put it back (``phlo migrate stack``).

The old stack's data is only ever read. A move

1. checks the project's SQL against the new query engine;
2. saves the orchestrator's history when it runs on this machine, and stops the
   old stack so that nothing loads while tables are copied;
3. installs both stacks' packages, selects the new providers and checks that
   they can do what the project's assets ask for;
4. starts only what copying needs, without the schedules, and copies every
   table, reads it back, hands the history over and creates the views;
5. drops the old stack's packages and starts the new stack.

A failure in any step puts the project's files, packages and services back as
they were. Afterwards the old stack's data is still in place, so the move can
be undone until something is loaded on the new one: from then on the two differ,
and going back is another move, which takes the new rows along.

Steps run as separate ``phlo`` processes, because the installed packages change
between them. Steps 2 to 4 of a table copy run in the orchestrator's container,
which is where every table store of a stack can be reached.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import yaml

from phlo.operations.run_history import history_dir

# A stack's first start installs packages in its containers, which takes minutes on
# a busy machine. Giving up on it would throw the copied tables away.
_START = ("services", "start", "--ready-timeout", "300")
_MOVES = Path(".phlo") / "state" / "stack-moves"
# A project's first `phlo services init` sets up its API and web UI in phlo.yaml and
# the two authorization files together, and leaves both out when it finds only these.
_FILES = (
    "pyproject.toml",
    "uv.lock",
    "phlo.yaml",
    ".phlo/authorization/roles.yaml",
    ".phlo/authorization/policies.yaml",
)
_COPY_RESULT = "copy.json"


class StackMoveError(Exception):
    """A move that could not be made; the project is as it was before."""

    def __init__(self, message: str, suggestions: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.suggestions = tuple(suggestions)


class Commands(Protocol):
    """How a move runs phlo, uv and the stack; tests put a recorder here."""

    def phlo(self, *args: str) -> str: ...

    def sync(self, *, frozen: bool) -> None: ...

    def running(self) -> list[str]: ...

    def has_containers(self, service: str) -> bool: ...

    def run_beside(self, service: str, argv: Sequence[str]) -> None: ...


@dataclass(frozen=True, slots=True)
class StackEdit:
    """The new contents of the project's files, with and without the old packages."""

    phlo_yaml: str
    pyproject_both: str
    pyproject_new: str


@dataclass
class MoveRecord:
    """One move, kept in the project so that it can be undone."""

    id: str
    source: str
    target: str
    source_store: str
    target_store: str
    status: str = "started"  # started | copied | completed | failed | undone
    # Set once the tables are copied, before the new stack can load anything.
    copied_at: str | None = None
    copied: list[str] = field(default_factory=list)
    was_running: bool = False
    # The old stack's orchestrator ran on this machine and kept its own record.
    local: bool = False
    result: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def moves(root: Path) -> list[MoveRecord]:
    """Every recorded move, oldest first."""
    found = []
    for path in sorted((root / _MOVES).glob("*/move.json")):
        found.append(MoveRecord(**json.loads(path.read_text(encoding="utf-8"))))
    return found


class StackMove:
    """Carries out one move and its undo."""

    def __init__(
        self,
        root: Path,
        commands: Commands,
        *,
        exec_service: str,
        progress: Callable[[str], None] = lambda _message: None,
    ) -> None:
        self.root = root
        self.commands = commands
        self.exec_service = exec_service
        self.progress = progress

    def move(self, record: MoveRecord, edit: StackEdit, *, replace: bool, local: bool) -> None:
        """Move the project; raises StackMoveError after putting everything back."""
        record.was_running = bool(self.commands.running())
        self._keep_files(record)
        self._save(record)
        try:
            self._forward(record, edit, self.exec_service, replace=replace, local=local)
        except BaseException as exc:
            record.status = "failed"
            record.copied = sorted({*record.copied, *self._copied(record)})
            self._save(record)
            self.progress("That failed. Putting the project back as it was")
            self._back(record)
            if not isinstance(exc, Exception):
                raise
            raise StackMoveError(
                message=f"The project did not move, and is as it was: {str(exc) or type(exc).__name__}",
                suggestions=[
                    f"The copied tables stay in {record.target}; the next try replaces them"
                ]
                if record.copied
                else [],
            ) from exc
        record.status = "completed"
        self._save(record)

    def _forward(
        self, record: MoveRecord, edit: StackEdit, service: str, *, replace: bool, local: bool
    ) -> None:
        if local:
            self.progress("Saving which days are loaded")
            self.commands.phlo("migrate", "history", "save", "--local", "--if-any")
            # A stopped stack has no containers either, but no record here.
            record.local = self._saved_history()["ran"]
        self._stop()
        self.progress(f"Installing the {record.target} packages")
        self._write("phlo.yaml", edit.phlo_yaml)
        self._write("pyproject.toml", edit.pyproject_both)
        self.commands.sync(frozen=False)
        self.commands.phlo("migrate", "stack-check")
        self.progress("Starting what copying needs")
        self.commands.phlo("services", "init", "--force")
        self.progress("Copying tables and reading them back")
        self._copy(record, service, replace=replace, history=local)
        record.status, record.copied_at = "copied", _now()
        self._save(record)
        self._stop()
        self.progress(f"Removing the {record.source} packages")
        self._write("pyproject.toml", edit.pyproject_new)
        self.commands.sync(frozen=False)
        self.commands.phlo("services", "init", "--force")
        self.progress(f"Starting the {record.target} stack")
        try:
            self.commands.phlo(*_START)
        except StackMoveError:
            # A first start prepares each container and can outlast its health
            # check; the copy is worth a second try, which finds that work done.
            self.progress("Not every service was ready in time. Starting again")
            self.commands.phlo(*_START)
        if not local and self._was_local(record.target):
            # Back where the orchestrator ran on this machine: without the new
            # loads its record would show their days as missing.
            self.progress("Telling the orchestrator on this machine what was loaded")
            self.commands.phlo("migrate", "history", "save")
            self.commands.phlo("migrate", "history", "load", "--local")

    def _was_local(self, stack: str) -> bool:
        return any(
            move.local and move.source == stack and move.status == "completed"
            for move in moves(self.root)
        )

    def _copy(self, record: MoveRecord, service: str, *, replace: bool, history: bool) -> None:
        argv = ["phlo", "migrate", "stack-copy", record.id]
        argv += ["--replace"] if replace else []
        argv += ["--history"] if history else []
        error: Exception | None = None
        try:
            self.commands.run_beside(service, argv)
        except StackMoveError as exc:
            error = exc
        record.result = self._result(record)
        record.copied = sorted({*record.copied, *self._copied(record)})
        failed: dict[str, list[str]] = {}
        for table in record.result.get("tables", []):
            if table["state"] == "failed":
                failed.setdefault(table["message"], []).append(table["table_name"])
        if failed:
            # A store that does not answer fails every table for one reason.
            reasons = "; ".join(f"{', '.join(names)}: {why}" for why, names in failed.items())
            raise StackMoveError(message=f"Not every table was copied: {reasons}")
        if error is not None:
            raise error

    def undo(self, record: MoveRecord) -> None:
        """Return to the stack the project came from; its tables never changed."""
        if record.status != "completed" or record.copied_at is None:
            raise StackMoveError(message=f"The move to {record.target} was not completed")
        if not self.commands.running():
            raise StackMoveError(
                message="The stack is not running, so phlo cannot tell whether it loaded anything",
                suggestions=["Run `phlo services start`, then try again"],
            )
        newer = self._loads_since(datetime.fromisoformat(record.copied_at))
        if newer:
            raise StackMoveError(
                message=(
                    f"The {record.target} stack has loaded data since the move, such as "
                    f"{newer[0]}. "
                    f"The {record.source} tables do not have them"
                ),
                suggestions=[
                    f"Take them along: `phlo migrate stack {record.source} --replace`",
                ],
            )
        self.progress(f"Going back to {record.source}")
        self._back(record)
        record.status = "undone"
        self._save(record)

    def _loads_since(self, moment: datetime) -> list[str]:
        self.commands.phlo("migrate", "history", "save")
        return [
            load["asset"] + (f" for {load['partition']}" if load["partition"] else "")
            for load in self._saved_history()["loads"]
            if datetime.fromisoformat(load["loaded_at"]) > moment
        ]

    def _saved_history(self) -> dict[str, Any]:
        return json.loads((history_dir(self.root) / "loads.json").read_text(encoding="utf-8"))

    def _back(self, record: MoveRecord) -> None:
        self._stop()
        kept = self._folder(record) / "files"
        for name in _FILES:
            if (kept / name).is_file():
                (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(kept / name, self.root / name)
            else:
                (self.root / name).unlink(missing_ok=True)
        self.commands.sync(frozen=True)
        self.commands.phlo("services", "init", "--force")
        if record.was_running:
            self.commands.phlo(*_START)

    def _stop(self) -> None:
        if self.commands.running():
            self.progress("Stopping the services")
            self.commands.phlo("services", "stop")

    def _write(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")

    def _folder(self, record: MoveRecord) -> Path:
        return self.root / _MOVES / record.id

    def _keep_files(self, record: MoveRecord) -> None:
        kept = self._folder(record) / "files"
        kept.mkdir(parents=True, mode=0o700)
        for name in _FILES:
            if (self.root / name).is_file():
                (kept / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.root / name, kept / name)

    def _save(self, record: MoveRecord) -> None:
        path = self._folder(record) / "move.json"
        path.write_text(json.dumps(record.to_dict(), indent=1) + "\n", encoding="utf-8")

    def _result(self, record: MoveRecord) -> dict[str, Any]:
        path = self._folder(record) / _COPY_RESULT
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def _copied(self, record: MoveRecord) -> list[str]:
        # A table that failed its check has rows in the new store as well.
        return [
            table["table_name"]
            for table in self._result(record).get("tables", [])
            if table["state"] in {"copied", "failed"} and table["written"]
        ]


def new_record(root: Path, *, source: str, target: str, stores: tuple[str, str]) -> MoveRecord:
    """Start the record of a move; tables a failed or undone one wrote may be replaced."""
    leftovers: set[str] = set()
    for move in moves(root):
        if move.target != target:
            continue
        if move.status in {"failed", "undone"}:
            # Nothing but the move wrote them: an undo is refused once a run has.
            leftovers |= set(move.copied)
        else:
            leftovers.clear()
    return MoveRecord(
        id=datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ"),
        source=source,
        target=target,
        source_store=stores[0],
        target_store=stores[1],
        copied=sorted(leftovers),
    )


def copy_into_new_stack(
    root: Path, move_id: str, *, replace: bool, history: bool
) -> dict[str, Any]:
    """The part of a move that runs beside the stores: tables, history and views."""
    from phlo.operations.run_history import restore_history
    from phlo.operations.table_migration import migrate_tables, resolve_transfer_store

    folder = root / _MOVES / move_id
    record = MoveRecord(**json.loads((folder / "move.json").read_text(encoding="utf-8")))
    report = migrate_tables(
        resolve_transfer_store(record.source_store),
        resolve_transfer_store(record.target_store),
        source_name=record.source_store,
        target_name=record.target_store,
        replace=replace or record.copied,
        verify_values=True,
    )
    result: dict[str, Any] = {"tables": report.to_dict()["tables"], "views": []}
    _write_result(folder, result)
    if not report.ok:
        return result
    if history:
        result["history"] = restore_history().to_dict()
    result["views"] = build_views()
    _write_result(folder, result)
    return result


def _write_result(folder: Path, result: dict[str, Any]) -> None:
    (folder / _COPY_RESULT).write_text(json.dumps(result, default=str), encoding="utf-8")


def build_views() -> list[dict[str, Any]]:
    """Create the views of every transformation provider the project uses."""
    from phlo.config.transformation import active_transformation_provider
    from phlo.plugins.base.transformation_provider import TransformationProviderPlugin
    from phlo.plugins.discovery._plugin_loading import discover_plugins

    providers = discover_plugins(plugin_type="transformation_provider", auto_register=False)
    selected = active_transformation_provider()
    built: list[dict[str, Any]] = []
    for provider in providers["transformation_provider"]:
        if not isinstance(provider, TransformationProviderPlugin):
            continue
        builder = provider.get_view_builder()
        if builder is None or (selected and provider.metadata.name != selected):
            continue
        built.extend(asdict(view) for view in builder())
    return built


class ProjectCommands:
    """Runs phlo from the project's own environment, and its Compose stack."""

    def __init__(self, root: Path, uv: str) -> None:
        from phlo.upgrade.engine import ComposeStack, subprocess_runner

        self.root = root
        self.uv = uv
        self._run = subprocess_runner
        self._stack = ComposeStack(root, subprocess_runner)

    def _checked(self, argv: Sequence[str], what: str) -> str:
        done = self._run(argv, cwd=self.root, timeout=3600)
        if done.returncode != 0:
            raise StackMoveError(message=f"{what} failed:\n{done.tail()}")
        return done.stdout

    def phlo(self, *args: str) -> str:
        argv = [self.uv, "run", "--frozen", "--no-sync", "phlo", *args]
        return self._checked(argv, f"`phlo {' '.join(args)}`")

    def sync(self, *, frozen: bool) -> None:
        self._checked([self.uv, "sync", *(["--frozen"] if frozen else [])], "Installing packages")

    def running(self) -> list[str]:
        return list(self._stack.running_services())

    def has_containers(self, service: str) -> bool:
        return service in self._stack.created_services()

    def run_beside(self, service: str, argv: Sequence[str]) -> None:
        """Run a command as ``service``, with the stores it reaches but not itself."""
        needed = self._needed_beside(service)
        if needed:
            args = [arg for name in needed for arg in ("--service", name)]
            self.phlo(*_START, *args)
        done = self._stack.run_oneoff(service, argv, ())
        if done.returncode != 0:
            raise StackMoveError(message=f"Copying failed:\n{done.tail()}")

    def _needed_beside(self, service: str) -> list[str]:
        """What ``service`` depends on, and the stack's storage, catalogue and engine.

        A service need not name the stores its packages reach, so the services
        of the ``core`` category are started as well. Neither runs schedules.
        """
        text = (self.root / ".phlo" / "docker-compose.yml").read_text(encoding="utf-8")
        composed = yaml.safe_load(text)["services"]
        listed = json.loads(self.phlo("services", "list", "--json"))["data"]
        needed = set((composed.get(service) or {}).get("depends_on") or [])
        for item in listed:
            definition = composed.get(item["name"])
            if item["category"] == "core" and definition and not definition.get("profiles"):
                needed.add(item["name"])
        return sorted(needed)


def require_uv_project(root: Path) -> str:
    """The uv that manages the project's packages; raises when nothing does."""
    uv = shutil.which("uv")
    if uv is None or not (root / "uv.lock").is_file():
        raise StackMoveError(
            message="Moving needs a project whose packages uv installs, to change and restore them",
            suggestions=["Install uv, run `uv sync` in the project, then try again"],
        )
    current = subprocess.run(
        [uv, "lock", "--check"], cwd=root, capture_output=True, text=True, check=False
    )
    if current.returncode != 0:
        raise StackMoveError(
            message="uv.lock does not match pyproject.toml, so the project could not be put back",
            suggestions=["Run `uv sync`, check that the project still works, then try again"],
        )
    return uv
