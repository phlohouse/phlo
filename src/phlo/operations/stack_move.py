"""Move a project to another stack, or put it back (``phlo migrate stack``).

The old stack's data is only ever read. A move

1. checks the project's SQL against the new query engine;
2. stops the old stack so that nothing loads meanwhile, starts only its stores,
   and exports every table and the record of loaded days to files;
3. installs the new stack's packages, selects its providers and checks that they
   can do what the project's assets ask for;
4. starts only the new stack's stores, without the schedules, loads every table,
   reads it back, hands the history over and creates the views;
5. starts the new stack.

A failure in any step puts the project's files, packages and services back as
they were. Afterwards the old stack's data is still in place, so the move can
be undone until something is loaded on the new one: from then on the two differ,
and going back is another move, which takes the new rows along.

Steps run as separate ``phlo`` processes, because the installed packages and the
settings change between them. The export and the import run where the project's
assets run on that stack (:mod:`phlo.operations.stack_copy`): in the orchestrator's
container, which reaches every store of the stack, or on this machine for a stack
that needs no services.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from phlo.config.layout import POLICIES_FILE, ROLES_FILE
from phlo.config.project import (
    clear_config_cache,
    get_enabled_disabled_service_names,
    runs_without_containers,
)
from phlo.config.project_file import (
    FileChange,
    ProjectFileError,
    project_file_names,
    read_project_document,
    write_changes,
)
from phlo.hostjobs import steps
from phlo.operations.generated_stack import BASELINE, file_digest
from phlo.operations.run_history import history_dir
from phlo.plugins.compose.native import forget_stopped
from phlo.yaml_reader import load_yaml

# A stack's first start installs packages in its containers, which takes minutes on
# a busy machine. Giving up on it would throw the copied tables away.
_START = ("services", "start", "--ready-timeout", "300")
_MOVES = Path(".phlo") / "state" / "stack-moves"
# What `phlo services init` writes that phlo reads: a stack without services has neither.
_COMPOSE = ".phlo/docker-compose.yml"
_SERVICE_ENV = ".phlo/overrides/.env"
# A project's first `phlo services init` sets up its API and web UI in phlo.yaml and
# the two access files together, and leaves both out when it finds only these.
_FILES = (
    "pyproject.toml",
    "uv.lock",
    ROLES_FILE,
    POLICIES_FILE,
    _SERVICE_ENV,
    # It lists the generated files that Git keeps.
    ".phlo/.gitignore",
    ".phlo/.gitattributes",
)
_PAGES = "observatory"
COPY_RESULT = "copy.json"
EXPORT_FOLDER = "tables"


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

    def enabled(self) -> set[str]: ...

    def without_containers(self) -> bool: ...

    def has_containers(self, service: str) -> bool: ...

    def build(self) -> None: ...

    def run_beside(self, service: str, argv: Sequence[str]) -> None: ...


@dataclass(frozen=True, slots=True)
class StackEdit:
    """The new contents of the project's files."""

    settings: list[FileChange]
    pyproject: str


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
    # Whether the old stack had services at all, for putting it back.
    had_services: bool = False
    # The old stack's orchestrator ran on this machine and kept its own record.
    local: bool = False
    # The old stack had Observatory, running or stopped, so the new one gets it too.
    pages: bool = False
    finished_at: str | None = None
    # Why it failed.
    error: str | None = None
    result: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def move_folder(root: Path, move_id: str) -> Path:
    """Where one move keeps its record, the project's old files and the exported tables."""
    return root / _MOVES / move_id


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
        exec_service: str | None,
        progress: Callable[[str], None] = lambda _message: None,
    ) -> None:
        self.root = root
        self.commands = commands
        # The container the assets run in on the stack the project is on now.
        self.exec_service = exec_service
        self.progress = progress

    def _begin(self, name: str) -> None:
        steps.step(name)
        self.progress(name)

    def move(self, record: MoveRecord, edit: StackEdit, *, replace: bool, local: bool) -> None:
        """Move the project; raises StackMoveError after putting everything back."""
        running = self.commands.running()
        record.was_running = bool(running)
        record.pages = _PAGES in running or _PAGES in self.commands.enabled()
        record.had_services = self._has_services()
        self._keep_files(record)
        self._save(record)
        try:
            self._forward(record, edit, replace=replace, local=local)
        except BaseException as exc:
            steps.went_wrong()
            record.status, record.finished_at = "failed", _now()
            record.error = str(exc) or type(exc).__name__
            record.copied = sorted({*record.copied, *self._copied(record)})
            self._save(record)
            self._begin("That failed. Putting the project back as it was")
            # Refused because someone edited the settings: nothing was written, and that edit stays.
            self._back(record, settings=not isinstance(exc, ProjectFileError))
            steps.worked()
            if not isinstance(exc, Exception):
                raise
            raise StackMoveError(
                message=f"The project did not move, and is as it was: {record.error}",
                suggestions=[
                    f"The copied tables stay in {record.target}; the next try replaces them"
                ]
                if record.copied
                else [],
            ) from exc
        finally:
            shutil.rmtree(self._folder(record) / EXPORT_FOLDER, ignore_errors=True)
        record.status, record.finished_at = "completed", _now()
        self._save(record)

    def _forward(self, record: MoveRecord, edit: StackEdit, *, replace: bool, local: bool) -> None:
        if local:
            self._begin("Saving which days are loaded")
            self.commands.phlo("migrate", "history", "save", "--local", "--if-any")
            # A stopped stack has no containers either, but no record here.
            record.local = self._saved_history()["ran"]
        self._stop()
        self._begin(f"Exporting the {record.source} tables")
        # A project can have an orchestrator with a service and never have used it.
        beside = self.exec_service if record.had_services else None
        self._run_part(record, beside, "stack-export", [] if record.local else ["--history"])
        self._stop()
        self._begin(f"Installing the {record.target} packages")
        write_changes(self.root, edit.settings)
        self._write("pyproject.toml", edit.pyproject)
        self.commands.sync(frozen=False)
        checked = json.loads(self.commands.phlo("migrate", "stack-check", "--json"))["data"]
        service = checked["exec_service"]
        self._write_services(wanted=service is not None)
        self._begin("Loading the tables and reading them back")
        try:
            self._run_part(record, service, "stack-import", ["--replace"] if replace else [])
        finally:
            record.result = self._result(record)
            record.copied = sorted({*record.copied, *self._copied(record)})
        record.status, record.copied_at = "copied", _now()
        self._save(record)
        if service is None:
            if record.was_running and self.commands.without_containers():
                if record.pages:
                    # Such a stack has these pages only when someone adds them.
                    self._begin("Adding Observatory")
                    self.commands.phlo("services", "add", _PAGES, "--no-start")
                self._begin("Starting the services that run without containers")
                self.commands.phlo(*_START)
            return
        self._stop()
        self._begin(f"Starting the {record.target} stack")
        try:
            self.commands.phlo(*_START)
        except StackMoveError:
            # A first start prepares each container and can outlast its health
            # check; the copy is worth a second try, which finds that work done.
            steps.part("Not every service was ready in time. Starting again")
            self.progress("Not every service was ready in time. Starting again")
            self.commands.phlo(*_START)
        if not local and self._was_local(record.target):
            # Back where the orchestrator ran on this machine: without the new
            # loads its record would show their days as missing.
            self._begin("Telling the orchestrator on this machine what was loaded")
            self.commands.phlo("migrate", "history", "save")
            self.commands.phlo("migrate", "history", "load", "--local")

    def _was_local(self, stack: str) -> bool:
        return any(
            move.local and move.source == stack and move.status == "completed"
            for move in moves(self.root)
        )

    def _run_part(
        self, record: MoveRecord, service: str | None, part: str, options: list[str]
    ) -> None:
        """Run one half of the copy where the assets run; raises naming the tables that failed."""
        argv = ["migrate", part, record.id, *options]
        error: Exception | None = None
        try:
            if service is None:
                self.commands.phlo(*argv)
            else:
                self.commands.run_beside(service, ["phlo", *argv])
        except StackMoveError as exc:
            error = exc
        failed: dict[str, list[str]] = {}
        for table in self._result(record).get("tables", []):
            if table["state"] == "failed":
                failed.setdefault(table["message"], []).append(table["table_name"])
        if failed:
            # A store that does not answer fails every table for one reason.
            reasons = "; ".join(f"{', '.join(names)}: {why}" for why, names in failed.items())
            raise StackMoveError(message=f"Not every table was copied: {reasons}")
        if error is not None:
            raise error

    def _has_services(self) -> bool:
        return (self.root / _COMPOSE).is_file()

    def _write_services(self, *, wanted: bool) -> None:
        """Generate the stack's services, or leave none behind that the project no longer has."""
        self._remove_generated()
        # What ran as a process would otherwise start as one again beside a stack in containers.
        forget_stopped(self.root)
        if wanted:
            self.commands.phlo("services", "init", "--force")
            # Containers would otherwise start from images with the other stack's packages.
            self._begin("Building the images that hold the project's packages")
            self.commands.build()
        else:
            for name in (_COMPOSE, _SERVICE_ENV, f".phlo/{BASELINE}"):
                (self.root / name).unlink(missing_ok=True)

    def _remove_generated(self) -> None:
        """Remove what ``phlo services init`` wrote for the services, except files edited since."""
        state = self.root / ".phlo"
        baseline = state / BASELINE
        if not baseline.is_file():
            return
        written = json.loads(baseline.read_text(encoding="utf-8")).get("files", {})
        for name, digest in written.items():
            path = self.root / name
            if path.parent in {self.root, state} or not path.is_relative_to(state):
                continue
            if path.is_file() and file_digest(self.root, name) == digest:
                path.unlink()
                with suppress(OSError):  # Something else is in that folder.
                    path.parent.rmdir()

    def undo(self, record: MoveRecord) -> None:
        """Return to the stack the project came from; its tables never changed."""
        if record.status != "completed" or record.copied_at is None:
            raise StackMoveError(message=f"The move to {record.target} was not completed")
        if self.exec_service is not None and not self.commands.running():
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
        self._begin(f"Going back to {record.source}")
        self._back(record)
        record.status = "undone"
        self._save(record)

    def _loads_since(self, moment: datetime) -> list[str]:
        self.commands.phlo("migrate", "history", "save", "--if-any")
        return [
            load["asset"] + (f" for {load['partition']}" if load["partition"] else "")
            for load in self._saved_history()["loads"]
            if datetime.fromisoformat(load["loaded_at"]) > moment
        ]

    def _saved_history(self) -> dict[str, Any]:
        return json.loads((history_dir(self.root) / "loads.json").read_text(encoding="utf-8"))

    def _back(self, record: MoveRecord, *, settings: bool = True) -> None:
        self._stop()
        kept = self._folder(record) / "files"
        for name in (*(project_file_names(kept) if settings else ()), *_FILES):
            if (kept / name).is_file():
                (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(kept / name, self.root / name)
            else:
                (self.root / name).unlink(missing_ok=True)
        clear_config_cache()
        self.commands.sync(frozen=True)
        self._write_services(wanted=record.had_services)
        if record.was_running:
            self.commands.phlo(*_START)

    def _stop(self) -> None:
        if self.commands.running():
            self._begin("Stopping the services")
            self.commands.phlo("services", "stop")

    def _write(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")
        clear_config_cache()

    def _folder(self, record: MoveRecord) -> Path:
        return move_folder(self.root, record.id)

    def _keep_files(self, record: MoveRecord) -> None:
        kept = self._folder(record) / "files"
        kept.mkdir(parents=True, mode=0o700)
        for name in (*project_file_names(self.root), *_FILES):
            if (self.root / name).is_file():
                (kept / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.root / name, kept / name)

    def _save(self, record: MoveRecord) -> None:
        path = self._folder(record) / "move.json"
        path.write_text(json.dumps(record.to_dict(), indent=1) + "\n", encoding="utf-8")

    def _result(self, record: MoveRecord) -> dict[str, Any]:
        path = self._folder(record) / COPY_RESULT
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

    def without_containers(self) -> bool:
        """Whether the project's services are processes, as phlo.yaml says now."""
        return runs_without_containers(self.root)

    def running(self) -> list[str]:
        if not self.without_containers():
            return list(self._stack.running_services())
        services = json.loads(self.phlo("services", "status", "--json"))["data"]
        return [item["service"] for item in services if item["state"] == "running"]

    def enabled(self) -> set[str]:
        """The services that phlo.yaml turns on."""
        return get_enabled_disabled_service_names(read_project_document(self.root))[0]

    def has_containers(self, service: str) -> bool:
        return service in self._stack.created_services()

    def build(self) -> None:
        """Build the images made from the project's packages; published ones are pulled."""
        started = self.enabled()
        own = [
            name
            for name, service in self._composed().items()
            if service.get("build")
            and (not service.get("image") or service.get("pull_policy") == "never")
            and (not service.get("profiles") or name in started)
        ]
        if own:
            done = self._stack.build(own)
            if done.returncode != 0:
                raise StackMoveError(message=f"Building the images failed:\n{done.tail()}")

    def _composed(self) -> dict[str, Any]:
        """The services of the generated Compose file."""
        return load_yaml((self.root / _COMPOSE).read_text(encoding="utf-8"))["services"]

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
        composed = self._composed()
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
