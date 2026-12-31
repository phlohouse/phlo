"""Plan, apply and roll back an in-place upgrade of a phlo lakehouse project.

The upgrade is driven by the target phlo release running from its own isolated
environment (``uv tool run``), never from the project's ``.venv``: applying an
upgrade replaces that environment, and the driver must survive it. Everything
the *old* release owns (stopping and starting its own stack) runs through the
project's ``uv run phlo``; everything the *target* release owns (generated
files, data migrations) runs from the driver.

Apply takes a lakehouse backup before it changes anything. Any failure after
that point stops the stack, restores the project's package lock and generated
files, reinstalls the previous packages, restores the backup and starts the
previous stack again. Nothing is deleted on success: the plan, journal,
file snapshot and backup stay so that ``rollback_upgrade`` can return to the
starting point later.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_version
from pathlib import Path
from typing import Any, Protocol

import click
from packaging.version import InvalidVersion, Version

from phlo.codemods import domains as codemod_domains
from phlo.config.project import read_older_format_in_memory, runs_without_containers
from phlo.config.project_file import (
    ProjectFileError,
    project_file_names,
    read_project_document,
    read_project_files,
)
from phlo.exceptions import PhloConfigError
from phlo.hostjobs import steps
from phlo.metadata_schema.ledger import overall_state
from phlo.plugins.compose.runtime_dirs import prepare_runtime_directories
from phlo.plugins.discovery._service_definition import ServiceUpgradePolicy
from phlo.process_lock import hold_lock, lock_is_free
from phlo.project_layout import DOMAINS
from phlo.upgrade.migrations import (
    DataAdoption,
    DataReload,
    UpgradeMigration,
    discover_adoptions,
    discover_migrations,
    discover_reloads,
)
from phlo.upgrade.paths import untested_upgrade_path
from phlo.yaml_reader import load_yaml

SCHEMA_VERSION = 4
UPGRADES_DIR = Path(".phlo") / "upgrades"
# For a package that comes from GitHub, uv first asks GitHub's API for the newest commit. That
# answer can be minutes old, and an upgrade would then miss what was just merged. Git is current.
NEWEST_COMMIT_FROM_GIT = {"UV_NO_GITHUB_FAST_PATH": "1"}
LOCK_NAME = "running.lock"
_FIRST_WITH_DOMAINS = Version("0.21.0")
PROJECT_FILES = ("pyproject.toml", "uv.lock")
STACK_RECORDS = (".phlo/upgrade-baseline.json", ".phlo/upgrade-rewrites.json")
# What `phlo services start` says when it waited for a service in vain.
_NOT_READY = "did not become ready"
# How long the others get when a start fails on a service that was down before.
BROKEN_BEFORE_TIMEOUT_SECONDS = 60
HEALTH_TIMEOUT_SECONDS = 600.0
OUTPUT_TAIL_LINES = 25
# Between the name of the failed step and the line that closes its output.
_FAILED_BUILD_STEP = re.compile(r"^------\n > \[.*\n((?:.*\n)+?)------$", re.MULTILINE)
_BUILD_CLOCK = re.compile(r"^\d+\.\d+ ")


class UpgradeError(Exception):
    """An upgrade refused or failed; ``hint`` says what the operator can do next."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint


class NothingNewer(UpgradeError):
    """The project already runs the newest release it can resolve."""

    def __init__(self, version: str) -> None:
        super().__init__(f"already on phlo {version}; nothing to upgrade")
        self.version = version


class DriverMismatch(UpgradeError):
    """The running phlo is not the target release, so it must not drive the upgrade."""

    def __init__(self, packages: Mapping[str, str]) -> None:
        super().__init__(
            f"phlo upgrade must run from phlo {packages['phlo']}, the release it installs",
            hint="run it through `uv tool run`; `phlo upgrade` does this for you",
        )
        self.packages = dict(packages)


def _failed_build_step(output: str) -> list[str]:
    """What the step that failed said. Docker ends with a copy of the Dockerfile instead."""
    found = _FAILED_BUILD_STEP.search(output)
    return [_BUILD_CLOCK.sub("", line) for line in found[1].splitlines()] if found else []


@dataclass(frozen=True, slots=True)
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""

    def tail(self) -> str:
        """The end of what it said, or for an image build, what the failed step said."""
        lines = _failed_build_step(self.stdout + "\n" + self.stderr)
        lines = lines or (self.stdout + "\n" + self.stderr).strip().splitlines()
        return "\n".join(lines[-OUTPUT_TAIL_LINES:])

    def reason(self) -> str:
        """What a phlo command said went wrong, without the progress before it."""
        lines = [line.rstrip() for line in self.tail().splitlines()]
        # phlo's sign for a failure, and what it said before 0.21.
        signs = ("✗ ", "x ", "Error: ")
        starts = [at for at, line in enumerate(lines) if line.startswith(signs)]
        if not starts:
            return "\n".join(lines)
        said = lines[starts[-1] :]
        said[0] = next(said[0].removeprefix(sign) for sign in signs if said[0].startswith(sign))
        # What to run next follows an empty line, and is for whoever ran that command.
        while said and "" in said and said[-1].strip().startswith("phlo "):
            said.pop()
        return "\n".join(line for line in said if line and not line.startswith("Run: "))


class Runner(Protocol):
    def __call__(
        self, argv: Sequence[str], *, cwd: Path, timeout: float | None = None
    ) -> CommandResult: ...


def subprocess_runner(
    argv: Sequence[str], *, cwd: Path, timeout: float | None = None
) -> CommandResult:
    """Run ``argv`` without inheriting the driver's virtual environment."""
    env = os.environ | NEWEST_COMMIT_FROM_GIT
    env.pop("VIRTUAL_ENV", None)
    try:
        if steps.followed(argv):
            completed = steps.run_followed(
                argv, capture_output=True, timeout=timeout, cwd=cwd, env=env
            )
        else:
            completed = subprocess.run(
                list(argv),
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
    except FileNotFoundError as exc:
        return CommandResult(127, "", f"{argv[0]}: not found ({exc})")
    except subprocess.TimeoutExpired as exc:
        return CommandResult(124, str(exc.stdout or ""), f"timed out after {timeout}s")
    return CommandResult(completed.returncode, completed.stdout, completed.stderr)


class Stack(Protocol):
    """What the engine needs to observe and drive the project's containers."""

    def running_services(self) -> tuple[str, ...]: ...

    def created_services(self) -> tuple[str, ...]:
        """Every service with a container, also one that keeps stopping."""
        ...

    def profiles_for(self, services: Sequence[str]) -> tuple[str, ...]: ...

    def stop_all(self) -> None: ...

    def wait_healthy(self, services: Sequence[str], timeout: float) -> list[str]: ...

    def run_oneoff(
        self, service: str, argv: Sequence[str], profiles: Sequence[str]
    ) -> CommandResult: ...

    def stop_services(self, services: Sequence[str], profiles: Sequence[str]) -> None: ...

    def start_services(self, services: Sequence[str], profiles: Sequence[str]) -> None: ...

    def exec(self, service: str, argv: Sequence[str]) -> CommandResult: ...

    def last_words(self, service: str) -> list[str]:
        """The last lines of a service's log, to say why it is down."""
        ...

    def table_counts(self) -> dict[str, int] | None:
        """Row counts of the tables services declare they can count, or None."""
        ...

    def adopt(self, adoption: DataAdoption) -> bool: ...


class Backups(Protocol):
    def steps(self, *, running: bool) -> list[str]:
        """What a page shows of making one, while the services run or not."""
        ...

    def create(self, root: Path, reason: str) -> str:
        """Make one and return its id. It leaves the services stopped, unless it fails."""
        ...

    def restore(
        self, root: Path, backup_id: str, *, options: Mapping[str, Any] | None = None
    ) -> None: ...

    def reload(self, root: Path, backup_id: str, reload: DataReload) -> dict[str, Any]: ...


@dataclass
class UpgradeContext:
    """Collaborators for one upgrade run; tests replace the side-effecting ones."""

    root: Path
    run: Runner = subprocess_runner
    stack: Stack | None = None
    backups: Backups | None = None
    migrations: tuple[UpgradeMigration, ...] | None = None
    adoptions: tuple[DataAdoption, ...] | None = None
    reloads: Mapping[str, DataReload] | None = None
    policies: Mapping[str, ServiceUpgradePolicy] | None = None
    run_starters: Sequence[str] | None = None
    report: Callable[[str], None] = lambda message: None
    python: str = sys.executable
    prefix: str = sys.prefix
    installed: Callable[[str], str | None] | None = None
    uv: str | None = None

    def __post_init__(self) -> None:
        self.root = self.root.resolve()
        if self.stack is None:
            self.stack = ComposeStack(self.root, self.run)
        if self.backups is None:
            self.backups = PhloBackups(lambda message: self.report(f"  {message}"))
        if self.installed is None:
            self.installed = _installed_version
        if self.uv is None:
            self.uv = shutil.which("uv") or "uv"

    def get_migrations(self) -> tuple[UpgradeMigration, ...]:
        if self.migrations is None:
            self.migrations = discover_migrations()
        return self.migrations

    def get_adoptions(self) -> tuple[DataAdoption, ...]:
        if self.adoptions is None:
            self.adoptions = discover_adoptions()
        return self.adoptions

    def get_reloads(self) -> Mapping[str, DataReload]:
        if self.reloads is None:
            self.reloads = discover_reloads()
        return self.reloads

    def get_run_starters(self) -> Sequence[str]:
        if self.run_starters is None:
            self.run_starters = _services_starting_runs()
        return self.run_starters

    def get_policies(self) -> Mapping[str, ServiceUpgradePolicy]:
        if self.policies is None:
            self.policies = declared_upgrade_policies()
        return self.policies


def _services_starting_runs() -> Sequence[str]:
    """The services that start runs on a schedule, as the project's orchestrator names them."""
    from phlo.capabilities.interfaces import CodeDeployOrchestrator
    from phlo.orchestrators.selection import get_active_orchestrator

    orchestrator = get_active_orchestrator()
    if not isinstance(orchestrator, CodeDeployOrchestrator):
        return ()
    return tuple(orchestrator.services_starting_runs())


def declared_upgrade_policies() -> dict[str, ServiceUpgradePolicy]:
    """Every installed service's declared upgrade policy, by service name."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    return {
        name: service.upgrade
        for name, service in ServiceDiscovery().discover().items()
        if service.upgrade is not None
    }


def _installed_version(name: str) -> str | None:
    try:
        return installed_version(name)
    except PackageNotFoundError:
        return None


@dataclass
class UpgradePlan:
    """A reviewed, mutation-free description of one upgrade."""

    token: str
    created_at: str
    project_root: str
    current: dict[str, str]
    target: dict[str, str]
    inputs: dict[str, str | None]
    candidate_lock_sha256: str
    stack_token: str
    stack_changes: list[dict[str, Any]]
    images: dict[str, list[str | None]]
    running_services: list[str]
    profiles: list[str]
    migrations: list[str]
    blockers: list[str]
    # The phlo.yaml rewrite apply makes (phlo.config.migrations), or {} for none.
    config: dict[str, Any] = field(default_factory=dict)
    # The files apply moves into a folder for each domain (phlo.codemods.domains), by
    # their old place, and the other files it changes, or {} for none.
    domains: dict[str, Any] = field(default_factory=dict)
    # Services whose image changes major version and whose data apply reloads
    # from the backup into a new data directory, by name:
    # {"postgres": {"from": 18, "to": 19}}. {} for none.
    major_changes: dict[str, dict[str, int]] = field(default_factory=dict)
    # Why this release was not tested upgrading straight from the installed one,
    # when the user accepted that with --allow-untested-path (phlo.upgrade.paths).
    untested_path: str | None = None
    # Counts up when the same upgrade was tried before, so that it keeps its own record.
    attempt: int = 1
    schema_version: int = SCHEMA_VERSION

    @property
    def from_version(self) -> str:
        return self.current["phlo"]

    @property
    def to_version(self) -> str:
        return self.target["phlo"]

    def to_dict(self) -> dict[str, Any]:
        body = asdict(self)
        if self.attempt == 1:
            # The phlo before this one can read the plan too, once it is back.
            del body["attempt"]
        if not self.domains:
            del body["domains"]
        return body


_ROLLBACK_SAID = "\nrollback: "


@dataclass
class UpgradeJournal:
    """Durable record of what apply and rollback did, for resuming and reporting."""

    token: str
    state: str = "planned"
    steps: list[dict[str, Any]] = field(default_factory=list)
    backup_id: str | None = None
    running_services: list[str] = field(default_factory=list)
    # Those that did not answer before, so the upgrade is not judged by them.
    broken_before: list[str] = field(default_factory=list)
    # Those that did not start again after going back, although everything else is back.
    not_started: list[str] = field(default_factory=list)
    profiles: list[str] = field(default_factory=list)
    table_counts: dict[str, int] | None = None
    migrations: list[dict[str, Any]] = field(default_factory=list)
    # Services named before their data is reloaded, so rollback knows to let the
    # previous major version initialise an empty data directory again, and the
    # evidence each reload returned.
    reloading: list[str] = field(default_factory=list)
    reloads: dict[str, dict[str, Any]] = field(default_factory=dict)
    error: str | None = None

    @property
    def reason(self) -> str:
        """Why the upgrade itself did not work, without what a rollback said."""
        return f"\n{self.error or ''}".split(_ROLLBACK_SAID)[0].strip()

    def left_down(self) -> str:
        """A sentence about services that did not start after going back, or nothing."""
        if not self.not_started:
            return ""
        return f"Everything is back, but {', '.join(self.not_started)} did not start."

    def to_dict(self) -> dict[str, Any]:
        body = asdict(self)
        for name in ("broken_before", "not_started"):
            if not body[name]:
                del body[name]
        return body


# --------------------------------------------------------------------------- helpers


def _sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _write_private(path: Path, content: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        temporary.chmod(mode)
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _write_json(path: Path, data: Mapping[str, Any]) -> None:
    _write_private(path, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode())


def _phlo_packages(lock_path: Path) -> dict[str, str]:
    """Return the phlo distributions pinned in a uv lock file."""
    try:
        document = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise UpgradeError(f"cannot read {lock_path.name}: {exc}") from exc
    # The project itself, and any local package, is not a release: a project
    # named "phlo-lakehouse" must not be upgraded as if it were published.
    local_sources = {"editable", "virtual", "directory"}
    packages = {
        str(package["name"]): str(package["version"])
        for package in document.get("package", [])
        if isinstance(package, dict)
        and "version" in package
        and not local_sources & set(package.get("source") or {})
        and (package.get("name") == "phlo" or str(package.get("name", "")).startswith("phlo-"))
    }
    if "phlo" not in packages:
        raise UpgradeError(
            f"{lock_path.name} does not lock phlo",
            hint="add phlo to the project dependencies and run `uv lock`",
        )
    return dict(sorted(packages.items()))


def _version(value: str) -> Version:
    try:
        return Version(value)
    except InvalidVersion as exc:
        raise UpgradeError(f"not a version: {value!r}") from exc


def _require_project(root: Path) -> None:
    if runs_without_containers(root):
        raise UpgradeError(
            "this project runs without containers, so it needs no plan",
            hint="run `phlo upgrade packages`",
        )
    missing = [
        name
        for name in ("phlo.yaml", "pyproject.toml", "uv.lock", ".phlo/docker-compose.yml")
        if not (root / name).is_file()
    ]
    if missing:
        hints = {
            "uv.lock": "run `uv sync` so the project's packages are locked",
            ".phlo/docker-compose.yml": "run `phlo services init` first",
        }
        raise UpgradeError(
            f"not an upgradable phlo project: missing {', '.join(missing)}",
            hint="; ".join(hints[name] for name in missing if name in hints) or None,
        )


def _require_driver(ctx: UpgradeContext, target: Mapping[str, str]) -> None:
    """Refuse unless this process is the target release, isolated from the project."""
    assert ctx.installed is not None
    prefix = Path(ctx.prefix).resolve()
    inside_project = prefix == ctx.root or ctx.root in prefix.parents
    if inside_project or any(ctx.installed(name) != wanted for name, wanted in target.items()):
        raise DriverMismatch(target)


def _input_digests(root: Path) -> dict[str, str | None]:
    return {name: _sha256(root / name) for name in (*PROJECT_FILES, *project_file_names(root))}


def has_changed_since(root: Path, plan: UpgradePlan) -> bool:
    """Whether someone edited the project's packages or settings after ``plan`` was made."""
    return _input_digests(root) != plan.inputs


def locked_release(root: Path) -> str:
    """The phlo release this project's lock file installs."""
    _require_project(root)
    return _phlo_packages(root / "uv.lock")["phlo"]


def _uv(ctx: UpgradeContext, *args: str) -> list[str]:
    assert ctx.uv is not None
    return [ctx.uv, *args]


def _project_phlo(ctx: UpgradeContext, *args: str) -> list[str]:
    """Run the project's own installed phlo (whatever version is synced now)."""
    return _uv(ctx, "run", "--frozen", "--no-sync", "phlo", *args)


PREVIOUS_GENERATED = "previous-generated"


# Releases before 0.19.0 chose some services in hash order, so one project can
# have been rendered in a few ways; each seed reproduces one of them.
RENDER_SEEDS = tuple(range(8))


def _render_previous_generated(ctx: UpgradeContext, root: Path, directory: Path) -> bool:
    """Render the installed release's pristine service files when none were recorded.

    Releases before 0.19.0 did not record which files they generated, so the
    review would call every changed file an operator edit. The installed
    release renders them again from phlo.yaml into ``directory``; a file counts
    as generated when one render matches it exactly, so any file the operator
    did edit still differs and still conflicts. Returns False when the project
    already records its generated files.
    """
    if (root / STACK_RECORDS[0]).exists() or not (root / ".phlo").is_dir():
        return False
    directory.mkdir(parents=True, mode=0o700)
    renders: list[Path] = []
    for seed in RENDER_SEEDS:
        render = directory / f"render-{seed}"
        render.mkdir(mode=0o700)
        for name in (*project_file_names(root), *PROJECT_FILES):
            if (root / name).exists():
                (render / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / name, render / name)
        (render / "seed.env").write_text(f"PYTHONHASHSEED={seed}\n", encoding="utf-8")
        _checked_in(
            ctx,
            _uv(
                ctx,
                "run",
                "--frozen",
                "--no-sync",
                "--project",
                str(root),
                "--env-file",
                str(render / "seed.env"),
                "phlo",
                "services",
                "init",
            ),
            render,
            "rendering the installed release's service files",
        )
        renders.append(render)
        if not _unmatched_renders(root, renders):
            break
    _merge_renders(root, renders, directory)
    for render in renders:
        shutil.rmtree(render)
    return True


def _rendered_files(render: Path) -> set[str]:
    phlo_dir = render / ".phlo"
    if not phlo_dir.is_dir():
        return set()
    return {path.relative_to(render).as_posix() for path in phlo_dir.rglob("*") if path.is_file()}


def _matching_render(root: Path, renders: list[Path], name: str) -> Path | None:
    """Return the render that produced the project's file.

    A file a provider command has since rewritten (and recorded) still matches
    the render it was rewritten from.
    """
    from phlo.operations.generated_stack import apply_rewrites, file_digest

    current = file_digest(root, name)
    if current is None:
        return None
    return next(
        (
            render
            for render in renders
            if (render / name).is_file()
            and apply_rewrites(root, {name: file_digest(render, name)})[name] == current
        ),
        None,
    )


def _unmatched_renders(root: Path, renders: list[Path]) -> set[str]:
    names = set().union(*(_rendered_files(render) for render in renders))
    return {
        name
        for name in names
        if (root / name).is_file() and _matching_render(root, renders, name) is None
    }


def _merge_renders(root: Path, renders: list[Path], directory: Path) -> None:
    """Keep, for each file, the render that matches the project, else the first."""
    for name in sorted(set().union(*(_rendered_files(render) for render in renders))):
        source = _matching_render(root, renders, name) or next(
            render for render in renders if (render / name).is_file()
        )
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
    for name in project_file_names(renders[0]):
        if (renders[0] / name).is_file():
            (directory / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(renders[0] / name, directory / name)


def _checked_in(ctx: UpgradeContext, argv: Sequence[str], cwd: Path, what: str):
    result = ctx.run(argv, cwd=cwd, timeout=900)
    if result.returncode != 0:
        raise UpgradeError(f"{what} failed (exit {result.returncode}):\n{result.tail()}")
    return result


def _driver_phlo(ctx: UpgradeContext, *args: str) -> list[str]:
    return [ctx.python, "-m", "phlo", *args]


def _checked(ctx: UpgradeContext, argv: Sequence[str], what: str, timeout: float | None = None):
    result = ctx.run(argv, cwd=ctx.root, timeout=timeout)
    if result.returncode != 0:
        raise UpgradeError(f"{what} failed (exit {result.returncode}):\n{result.reason()}")
    return result


def _upgrade_dir(root: Path, token: str) -> Path:
    return root / UPGRADES_DIR / token


# --------------------------------------------------------------------------- plan


def plan_upgrade(
    ctx: UpgradeContext, *, to: str | None = None, allow_untested_path: bool = False
) -> UpgradePlan:
    """Resolve the target release and review every change without applying any.

    A target more than two release lines ahead of the installed release is a
    blocker unless ``allow_untested_path`` accepts it (phlo.upgrade.paths).
    """
    root = ctx.root
    _require_project(root)
    current = _phlo_packages(root / "uv.lock")

    (root / UPGRADES_DIR).mkdir(parents=True, exist_ok=True, mode=0o700)
    (root / UPGRADES_DIR).chmod(0o700)
    staging = root / UPGRADES_DIR / f"staging-{uuid.uuid4().hex[:12]}"
    project = staging / "project"
    project.mkdir(parents=True, mode=0o700)
    try:
        for name in PROJECT_FILES:
            shutil.copy2(root / name, project / name)
        upgrade_args: list[str] = []
        for name in current:
            upgrade_args += ["--upgrade-package", f"phlo=={to}" if name == "phlo" and to else name]
        steps.step("Look for the newest release")
        ctx.report(f"Resolving {'phlo ' + to if to else 'the latest phlo'} for this project")
        result = ctx.run(_uv(ctx, "lock", *upgrade_args), cwd=project, timeout=900)
        if result.returncode != 0:
            raise UpgradeError(
                f"could not resolve the upgraded package set:\n{result.tail()}",
                hint="check the version exists and that pyproject.toml does not pin phlo",
            )
        target = _phlo_packages(project / "uv.lock")
        if _version(target["phlo"]) < _version(current["phlo"]):
            raise UpgradeError(
                f"phlo {target['phlo']} is older than the installed {current['phlo']}",
                hint="downgrades are not upgrades; use `phlo upgrade rollback` for an applied upgrade",
            )
        if target == current:
            raise NothingNewer(current["phlo"])
        _require_driver(ctx, target)

        config, config_blockers = _plan_config(ctx, root)
        domains, domains_blockers = _plan_domains(ctx, root, current["phlo"])
        steps.step("Work out what changes")
        ctx.report("Reviewing generated service files against the new release")
        stack_path = staging / "stack-plan.json"
        # Review generated files against phlo.yaml as apply will rewrite it.
        preview = ["--read-older-config-format"] if config else []
        previous = staging / PREVIOUS_GENERATED
        baseline = (
            ["--previous-generated", str(previous)]
            if _render_previous_generated(ctx, root, previous)
            else []
        )
        review = [
            "services",
            "upgrade",
            "--dry-run",
            "--major-by-upgrade",
            *preview,
            *baseline,
            "--output",
            str(stack_path),
        ]
        _checked(ctx, _driver_phlo(ctx, *review), "reviewing generated service files")
        stack = json.loads(stack_path.read_text(encoding="utf-8"))
        stack_token = _stack_token(stack_path)

        blockers = [
            f"{change['path']}: edited since it was generated; move the edit into "
            "phlo.yaml or .phlo/overrides/compose.yaml, then plan again"
            for change in stack["files"]
            if change["state"] == "conflict"
        ]
        blockers += list(stack.get("migrations", []))
        blockers += [*config_blockers, *domains_blockers]
        untested = untested_upgrade_path(current["phlo"], target["phlo"])
        if untested is not None and not allow_untested_path:
            blockers.append(untested)

        assert ctx.stack is not None
        running = sorted(ctx.stack.running_services())
        # Apply skips migrations for services this stack does not run.
        stack_services = set(_services_to_start(root, running))
        plan = UpgradePlan(
            token="",
            created_at=_now(),
            project_root=str(root),
            current=current,
            target=target,
            inputs=_input_digests(root),
            candidate_lock_sha256=_sha256(project / "uv.lock") or "",
            stack_token=stack_token,
            stack_changes=[
                {key: change[key] for key in ("path", "state", "before", "after", "mode")}
                for change in stack["files"]
                if change["state"] != "unchanged"
            ],
            images={name: list(pair) for name, pair in sorted(stack["images"].items())},
            running_services=running,
            profiles=list(ctx.stack.profiles_for(running)),
            migrations=[
                migration.id
                for migration in ctx.get_migrations()
                if migration.service in stack_services
            ],
            blockers=blockers,
            config=config,
            domains=domains,
            major_changes=_major_changes(ctx, stack["images"]),
            untested_path=untested if allow_untested_path else None,
        )
        plan.token = _plan_token(plan)
        while (_upgrade_dir(root, plan.token) / "journal.json").exists():
            plan.attempt += 1
            plan.token = _plan_token(plan)
        final = _upgrade_dir(root, plan.token)
        if final.exists():
            shutil.rmtree(final)
        _write_json(staging / "plan.json", plan.to_dict())
        staging.replace(final)
        return plan
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _plan_config(ctx: UpgradeContext, root: Path) -> tuple[dict[str, Any], list[str]]:
    """The phlo.yaml rewrite this (target) release needs, reviewed in memory."""
    from phlo.config.migrations import ConfigFormatError, plan_config_migration

    if not (root / "phlo.yaml").is_file():
        return {}, []
    try:
        migration = plan_config_migration(read_project_files(root).texts)
    except (ConfigFormatError, ProjectFileError) as exc:
        return {}, [f"phlo.yaml: {exc}"]
    if migration.blockers:
        return {}, [f"phlo.yaml: {blocker}" for blocker in migration.blockers]
    if not migration.pending:
        return {}, []
    ctx.report(
        f"phlo.yaml will be rewritten from format {migration.from_version} "
        f"to {migration.to_version}"
    )
    payload = migration.to_dict()
    kept = ("from_version", "to_version", "steps", "diff", "changes", "new_sha256")
    return {key: payload[key] for key in kept}, []


def _plan_domains(
    ctx: UpgradeContext, root: Path, installed: str
) -> tuple[dict[str, Any], list[str]]:
    """The move into a folder for each domain, for a project of a phlo that had none."""
    if _version(installed) >= _FIRST_WITH_DOMAINS:
        return {}, []
    try:
        planned = codemod_domains.plan(root)
    except PhloConfigError as exc:
        return {}, [f"the move into a folder for each domain: {exc}"]
    if not planned.needed:
        return {}, []
    ctx.report("The project's code will move into a folder for each domain, in domains/")
    return _domains_said(planned), []


def _domains_said(planned: codemod_domains.Plan) -> dict[str, Any]:
    """What the plan keeps of the move: every file it touches."""
    return {
        "moves": dict(planned.moves),
        "changed": sorted({edit.was_at for edit in planned.edits}),
        "added": sorted(planned.created),
        "removed": sorted(planned.dropped),
    }


def _files_moved(domains: Mapping[str, Any]) -> list[str]:
    """Every path that the move writes or removes."""
    if not domains:
        return []
    moves = domains["moves"]
    return [*moves, *moves.values(), *domains["changed"], *domains["added"], *domains["removed"]]


def _major_changes(
    ctx: UpgradeContext, images: Mapping[str, Sequence[str | None]]
) -> dict[str, dict[str, int]]:
    """The major-version changes apply makes by reloading data from the backup.

    A service takes part when its ``upgrade`` declaration says
    ``major_change: reload-from-backup``. ``phlo services upgrade`` blocks any
    image change it cannot classify, so a plan without blockers only reaches
    here with two known majors.
    """
    from phlo.backup.postgres import image_major

    changes: dict[str, dict[str, int]] = {}
    for name, policy in sorted(ctx.get_policies().items()):
        if policy.major_change != "reload-from-backup":
            continue
        before, after = (list(images.get(name) or ()) + [None, None])[:2]
        old_major, new_major = image_major(before), image_major(after)
        if old_major is None or new_major is None or old_major == new_major:
            continue
        changes[name] = {"from": old_major, "to": new_major}
    return changes


def _stack_token(path: Path) -> str:
    from phlo.operations.generated_stack import GeneratedStackPlan

    return GeneratedStackPlan.model_validate_json(path.read_text(encoding="utf-8")).token()


def _plan_token(plan: UpgradePlan) -> str:
    body = {
        key: value for key, value in plan.to_dict().items() if key not in {"token", "created_at"}
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def load_plan(root: Path, token: str | None = None) -> UpgradePlan:
    """Load a saved plan by token, or the most recent one."""
    root = root.resolve()
    if token is None:
        plans = sorted(
            (root / UPGRADES_DIR).glob("*/plan.json"), key=lambda path: path.stat().st_mtime
        )
        if not plans:
            raise UpgradeError("no upgrade has been planned", hint="run `phlo upgrade plan`")
        path = plans[-1]
    else:
        if not token.isalnum():
            raise UpgradeError(f"not an upgrade plan token: {token!r}")
        path = _upgrade_dir(root, token) / "plan.json"
        if not path.is_file():
            raise UpgradeError(f"no upgrade plan {token}", hint="run `phlo upgrade plan`")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != SCHEMA_VERSION:
        raise UpgradeError("this upgrade plan was written by another phlo; plan again")
    plan = UpgradePlan(**data)
    if Path(plan.project_root) != root or _plan_token(plan) != plan.token:
        raise UpgradeError("the upgrade plan does not belong to this project or was edited")
    return plan


def upgrade_history(root: Path) -> list[dict[str, Any]]:
    """Summaries of every saved plan and its journal, oldest first.

    An upgrade that no process works on any more, say after a power cut, is interrupted.
    """
    root = root.resolve()
    nobody = lock_is_free(root / UPGRADES_DIR / LOCK_NAME)
    history = []
    for path in sorted(
        (root / UPGRADES_DIR).glob("*/plan.json"), key=lambda item: item.stat().st_mtime
    ):
        data = json.loads(path.read_text(encoding="utf-8"))
        journal = load_journal(root, data["token"])
        state = journal.state if journal else "planned"
        history.append(
            {
                "token": data["token"],
                "from": data["current"]["phlo"],
                "to": data["target"]["phlo"],
                "created_at": data["created_at"],
                "state": "interrupted" if state == "in_progress" and nobody else state,
                "backup_id": journal.backup_id if journal else None,
            }
        )
    return history


def load_journal(root: Path, token: str) -> UpgradeJournal | None:
    path = _upgrade_dir(root.resolve(), token) / "journal.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    # Journals written before data reloads were declared by services.
    replaced = data.pop("postgres_replaced", False)
    evidence = data.pop("postgres", None)
    if replaced:
        data.setdefault("reloading", ["postgres"])
    if evidence:
        data.setdefault("reloads", {"postgres": evidence})
    return UpgradeJournal(**data)


# --------------------------------------------------------------------------- apply


# What a page calls a step: the same words in every upgrade, so that it can tell how long it takes.
_STEP_NAMES = {
    "hold": "Hold scheduled runs",
    "check": "Count the rows",
    "backup": "Back up the lakehouse",
    "stop": "Stop the services",
    "packages": "Install the new packages",
    "config": "Rewrite phlo.yaml",
    "domains": "Move the code into a folder for each domain",
    "files": "Update the service files",
    "migrate": "Update phlo's own records",
    "start": "Start the services",
    "verify": "Check services and data",
    "rollback-stop": "Stop the services",
    "rollback-files": "Put the project's files back",
    "rollback-packages": "Install the packages of before",
    "rollback-data": "Put the data of before back",
    "rollback-start": "Start the services",
}


def _coming(ctx: UpgradeContext, plan: UpgradePlan, running: bool) -> list[str]:
    """The steps of an apply that goes well, in their order."""
    names = [
        *(["hold"] if running and ctx.get_run_starters() else []),
        *("check", "backup"),
        *(["stop"] if running else []),
        "packages",
        *(["config"] if plan.config else []),
        *(["domains"] if plan.domains else []),
        *("files", "migrate", "start", "verify"),
    ]
    assert ctx.backups is not None
    found = [_STEP_NAMES[name] for name in names]
    after = names.index("backup") + 1
    return [*found[:after], *ctx.backups.steps(running=running), *found[after:]]


class _Run:
    """One apply or rollback: journal bookkeeping and the project lock."""

    def __init__(self, ctx: UpgradeContext, plan: UpgradePlan, journal: UpgradeJournal) -> None:
        self.ctx = ctx
        self.plan = plan
        self.journal = journal
        self.directory = _upgrade_dir(ctx.root, plan.token)

    def save(self) -> None:
        _write_json(self.directory / "journal.json", self.journal.to_dict())

    def step(self, name: str, detail: str | None = None) -> None:
        steps.step(_STEP_NAMES.get(name) or detail or name)
        self.ctx.report(detail or name)
        self.journal.steps.append({"step": name, "at": _now()})
        self.save()


@contextlib.contextmanager
def _alone(root: Path) -> Generator[None]:
    """Hold the project for one apply or rollback. A process that ends lets go of it."""
    lock = root / UPGRADES_DIR / LOCK_NAME
    lock.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with hold_lock(lock) as held:
        if not held:
            raise UpgradeError("another upgrade or rollback is running")
        yield


def apply_upgrade(
    ctx: UpgradeContext, token: str | None = None, *, rollback_on_failure: bool = True
) -> UpgradeJournal:
    """Apply a reviewed plan; on failure, put the project back where it started."""
    # This release backs up (and on failure restores) the project before the
    # reviewed phlo.yaml rewrite runs, and after a rollback puts the old file
    # back, so it reads an older format here as the rewrite will leave it.
    with read_older_format_in_memory():
        return _apply_upgrade(ctx, token, rollback_on_failure=rollback_on_failure)


def _apply_upgrade(
    ctx: UpgradeContext, token: str | None, *, rollback_on_failure: bool
) -> UpgradeJournal:
    root = ctx.root
    plan = load_plan(root, token)
    journal = load_journal(root, plan.token)
    if journal is not None and journal.state == "applied":
        ctx.report(f"Upgrade {plan.token} is already applied")
        return journal
    # An aborted apply changed nothing, so the same plan can run again.
    if journal is not None and journal.state not in {"planned", "aborted", "rolled_back"}:
        raise UpgradeError(
            f"upgrade {plan.token} is {journal.state}",
            hint=f"run `{_go_back(plan.token)}` before trying again",
        )
    if plan.blockers:
        raise UpgradeError(
            "the plan has blockers:\n- " + "\n- ".join(plan.blockers),
            hint="resolve them and run `phlo upgrade plan` again",
        )
    _require_driver(ctx, plan.target)
    if has_changed_since(root, plan):
        raise UpgradeError(
            "the project changed since this plan was made", hint="run `phlo upgrade plan` again"
        )
    candidate = _upgrade_dir(root, plan.token) / "project" / "uv.lock"
    if _sha256(candidate) != plan.candidate_lock_sha256:
        raise UpgradeError("the planned package lock is missing or was edited; plan again")

    with _alone(root):
        run = _Run(ctx, plan, UpgradeJournal(token=plan.token, state="in_progress"))
        return _apply_alone(run, candidate, rollback_on_failure=rollback_on_failure)


def _go_back(token: str) -> str:
    return f"phlo upgrade rollback {token} --confirm {token}"


def _apply_alone(run: _Run, candidate: Path, *, rollback_on_failure: bool) -> UpgradeJournal:
    ctx, plan, root = run.ctx, run.plan, run.ctx.root
    assert ctx.stack is not None and ctx.backups is not None
    held: list[str] = []
    try:
        run.journal.running_services = sorted(ctx.stack.running_services())
        run.journal.broken_before = broken_services(ctx.stack)
        run.journal.profiles = list(ctx.stack.profiles_for(run.journal.running_services))
        steps.coming(_coming(ctx, plan, bool(run.journal.running_services)))
        _snapshot(run)
        # What a scheduled run loads after the backup would be gone after a rollback, so
        # none starts from here until the new release does.
        held = [name for name in ctx.get_run_starters() if name in run.journal.running_services]
        if held:
            run.step("hold", "Holding scheduled runs until the upgrade is done")
            ctx.stack.stop_services(held, run.journal.profiles)
        run.step("check", "Counting table rows before the upgrade")
        run.journal.table_counts = (
            ctx.stack.table_counts() if run.journal.running_services else None
        )
        run.step("backup", "Backing up the lakehouse")
        run.journal.backup_id = ctx.backups.create(
            root, reason=f"before upgrade {plan.from_version} -> {plan.to_version}"
        )
        run.save()
        steps.no_way_back()
    except (Exception, KeyboardInterrupt) as exc:
        steps.went_wrong()
        run.journal.state = "aborted"
        run.journal.error = str(exc) or "stopped"
        run.save()
        outcome = "nothing was changed"
        if held or run.journal.backup_id:
            try:
                # A backup that worked left all of them stopped.
                now = ctx.stack.running_services()
                down = [n for n in run.journal.running_services if n in held or n not in now]
                if down:  # No name at all means every service.
                    ctx.stack.start_services(down, run.journal.profiles)
            except UpgradeError as start_exc:
                outcome += f", but not every service runs again: {start_exc}"
        if isinstance(exc, KeyboardInterrupt):
            raise UpgradeError(f"the upgrade was stopped ({outcome})") from exc
        raise _as_upgrade_error(exc, outcome) from exc

    try:
        _forward(run, candidate)
    except Exception as exc:
        steps.went_wrong()
        run.journal.state = "failed"
        run.journal.error = str(exc)
        run.save()
        if not rollback_on_failure:
            raise _as_upgrade_error(exc, f"left as failed; run `{_go_back(plan.token)}`") from exc
        ctx.report(f"Upgrade failed; rolling back to phlo {plan.from_version}")
        try:
            _rollback(run)
        except Exception as rollback_exc:
            run.journal.state = "rollback_failed"
            run.journal.error = f"{exc}{_ROLLBACK_SAID}{rollback_exc}"
            run.save()
            raise UpgradeError(
                f"upgrade failed and so did the rollback:\n{exc}\nrollback: {rollback_exc}",
                hint=f"backup {run.journal.backup_id} and the file snapshot in "
                f"{run.directory} are intact; fix the cause and run "
                f"`{_go_back(plan.token)}`",
            ) from rollback_exc
        steps.worked()
        raise UpgradeError(
            f"upgrade to phlo {plan.to_version} failed and was rolled back to "
            f"phlo {plan.from_version}:\n{exc}\n{run.journal.left_down()}".rstrip()
        ) from exc
    run.journal.state = "applied"
    run.journal.error = None
    run.save()
    return run.journal


def _as_upgrade_error(exc: Exception, outcome: str) -> UpgradeError:
    if isinstance(exc, UpgradeError):
        return UpgradeError(f"{exc} ({outcome})", hint=exc.hint)
    return UpgradeError(f"{type(exc).__name__}: {exc} ({outcome})")


def _snapshot(run: _Run) -> None:
    """Keep exact copies of every project file the upgrade may change."""
    root = run.ctx.root
    snapshot = run.directory / "snapshot"
    if snapshot.exists():
        shutil.rmtree(snapshot)
    paths = [
        *PROJECT_FILES,
        *project_file_names(root),
        *STACK_RECORDS,
        *(c["path"] for c in run.plan.stack_changes),
        *_files_moved(run.plan.domains),
    ]
    manifest: dict[str, int | None] = {}
    for relative in dict.fromkeys(paths):
        source = root / relative
        if source.is_symlink():
            raise UpgradeError(f"refusing to snapshot symlinked {relative}")
        if source.is_file():
            _write_private(snapshot / "files" / relative, source.read_bytes())
            manifest[relative] = source.stat().st_mode & 0o777
        else:
            manifest[relative] = None
    # The generated-file apply keeps its own originals and receipt here. A
    # rollback must remove them, or retrying the same plan finds a receipt for
    # files that are no longer in place and refuses.
    receipts = root / ".phlo" / "upgrade-backups"
    existing = sorted(path.name for path in receipts.iterdir()) if receipts.is_dir() else []
    _write_json(snapshot / "manifest.json", {"files": manifest, "receipts": existing})


def _restore_snapshot(run: _Run) -> None:
    root = run.ctx.root
    snapshot = run.directory / "snapshot"
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    for relative, mode in manifest["files"].items():
        target = root / relative
        if mode is None:
            target.unlink(missing_ok=True)
        else:
            _write_private(target, (snapshot / "files" / relative).read_bytes(), mode)
    if run.plan.domains:
        codemod_domains.remove_empty(root / DOMAINS)
    receipts = root / ".phlo" / "upgrade-backups"
    if receipts.is_dir():
        for path in receipts.iterdir():
            if path.name not in manifest["receipts"]:
                shutil.rmtree(path, ignore_errors=True)


def _forward(run: _Run, candidate: Path) -> None:
    ctx, plan, journal = run.ctx, run.plan, run.journal
    assert ctx.stack is not None
    root = ctx.root

    # Taking the stack down removes its containers, and with them any data an
    # earlier release kept inside one; move that data onto its volume first.
    for adoption in ctx.get_adoptions():
        if ctx.stack.adopt(adoption):
            ctx.report(f"Moved {adoption.description} onto the {adoption.volume} volume")

    if journal.running_services:
        run.step("stop", f"Stopping the phlo {plan.from_version} stack")
        _stop(ctx, journal.profiles)

    run.step("packages", f"Installing phlo {plan.to_version} into the project")
    _write_private(
        root / "uv.lock", candidate.read_bytes(), (root / "uv.lock").stat().st_mode & 0o777
    )
    _checked(ctx, _uv(ctx, "sync", "--frozen"), "installing the upgraded packages", timeout=1800)

    if plan.config:
        run.step(
            "config",
            f"Rewriting phlo.yaml from format {plan.config['from_version']} "
            f"to {plan.config['to_version']}",
        )
        _checked(
            ctx,
            _project_phlo(
                ctx,
                "migrate",
                "config",
                "--write",
                "--expect-sha256",
                str(plan.config["new_sha256"]),
            ),
            "rewriting phlo.yaml",
        )

    if plan.domains:
        run.step("domains", "Moving the project's code into a folder for each domain")
        planned = codemod_domains.plan(root)
        if _domains_said(planned) != plan.domains:
            raise UpgradeError("the project's files changed since the plan was made; plan again")
        codemod_domains.apply(planned)

    run.step("files", "Updating generated service files")
    # Generated files can name paths inside the environment that rendered them
    # (build contexts of installed packages), so they are rendered again by the
    # project's own, now upgraded, environment. Only files the plan reviewed, in
    # the way it reviewed them, may change; anything else is refused.
    stack_path = run.directory / "stack-apply.json"
    previous = run.directory / PREVIOUS_GENERATED
    baseline = ["--previous-generated", str(previous)] if previous.is_dir() else []
    _checked(
        ctx,
        _project_phlo(
            ctx,
            "services",
            "upgrade",
            "--dry-run",
            "--major-by-upgrade",
            *baseline,
            "--output",
            str(stack_path),
        ),
        "re-reviewing generated service files",
    )
    stack = json.loads(stack_path.read_text(encoding="utf-8"))
    rendered = {c["path"]: c["state"] for c in stack["files"] if c["state"] != "unchanged"}
    reviewed = {change["path"]: change["state"] for change in plan.stack_changes}
    unreviewed = {path: state for path, state in rendered.items() if reviewed.get(path) != state}
    if unreviewed or stack.get("migrations"):
        raise UpgradeError(
            "the upgraded release would change generated files the plan did not review: "
            + ", ".join(f"{path} ({state})" for path, state in sorted(unreviewed.items()))
            + "".join(f"; {blocker}" for blocker in stack.get("migrations", []))
        )
    if rendered:
        _checked(
            ctx,
            _project_phlo(
                ctx,
                "services",
                "upgrade",
                "--apply",
                str(stack_path),
                "--confirm",
                _stack_token(stack_path),
                "--major-by-upgrade",
                *baseline,
            ),
            "updating generated service files",
        )

    for service, change in plan.major_changes.items():
        assert ctx.backups is not None and journal.backup_id is not None
        reload = ctx.get_reloads().get(service)
        if reload is None:
            raise UpgradeError(
                f"{service} moves from major version {change['from']} to {change['to']} but no "
                "installed package registers how to reload its data (phlo.upgrade_reloads)"
            )
        label = ctx.get_policies()[service].label or service
        run.step(
            f"reload-{service}",
            f"Moving {label} {change['from']} data to {label} {change['to']} "
            f"from backup {journal.backup_id}",
        )
        journal.reloading.append(service)
        run.save()
        journal.reloads[service] = ctx.backups.reload(root, journal.backup_id, reload)
        run.save()

    # Migrations run before anything that writes starts: a service of the new
    # release refuses to serve a schema with a pending offline step.
    run.step("migrate", "Running data migrations")
    journal.migrations = _migrate(
        ctx, _services_to_start(root, journal.running_services), journal.profiles
    )
    run.save()

    run.step("start", f"Starting the phlo {plan.to_version} stack")
    _start(
        ctx,
        journal.profiles,
        journal.broken_before,
    )

    run.step("verify", "Checking services and data")
    _verify(ctx, journal)

    if not journal.running_services:
        run.step("stop", "Stopping the stack again, as it was before the upgrade")
        _stop(ctx, journal.profiles)


def _stop(ctx: UpgradeContext, profiles: Sequence[str]) -> None:
    args = [arg for profile in profiles for arg in ("--profile", profile)]
    result = ctx.run(_project_phlo(ctx, "services", "stop", *args), cwd=ctx.root, timeout=600)
    assert ctx.stack is not None
    if result.returncode != 0 or ctx.stack.running_services():
        # The project's own CLI may be the broken part; stop the containers directly.
        ctx.stack.stop_all()
    if ctx.stack.running_services():
        raise UpgradeError("could not stop the stack")


def _start(
    ctx: UpgradeContext,
    profiles: Sequence[str],
    broken_before: Sequence[str] = (),
) -> None:
    """Start the stack. A service that was down before may stay down."""
    # Some releases start only the profile's services when given --profile, so
    # start the default services first and the profiles after them.
    commands = [([], "starting services")]
    if profiles:
        args = [arg for profile in profiles for arg in ("--profile", profile)]
        commands.append((args, f"starting {', '.join(profiles)} services"))
    for args, what in commands:
        try:
            _checked(ctx, _project_phlo(ctx, "services", "start", *args), what, timeout=3600)
        except UpgradeError as exc:
            assert ctx.stack is not None
            # Starting waits for the services by itself, so there is no need to wait again.
            timeout = 0 if _NOT_READY in str(exc) else BROKEN_BEFORE_TIMEOUT_SECONDS
            unhealthy = ctx.stack.wait_healthy(ctx.stack.created_services(), timeout)
            down = [name for name in unhealthy if name not in broken_before]
            if _NOT_READY in str(exc) and down:
                raise UpgradeError(_down(ctx, down)) from exc
            if down or not broken_before:
                raise


def broken_services(stack: Stack) -> list[str]:
    """Services that are down or not healthy, on a stack that runs."""
    return _not_serving(stack) if stack.running_services() else []


def _not_serving(stack: Stack) -> list[str]:
    return sorted(stack.wait_healthy(stack.created_services(), 0))


def _down(ctx: UpgradeContext, services: Sequence[str]) -> str:
    """Name the services that did not start, with the last lines of their logs."""
    assert ctx.stack is not None
    parts = []
    for service in sorted(services):
        words = ctx.stack.last_words(service)
        parts.append(
            "\n".join([f"{service} did not start. The last lines of its log:", *words])
            if words
            else f"{service} did not start, and its log is empty."
        )
    return "\n".join(parts)


def _services_to_start(root: Path, running: Sequence[str]) -> list[str]:
    """The services the upgrade starts: those running before, else the defaults."""
    if running:
        return list(running)
    path = root / ".phlo" / "docker-compose.yml"
    compose = load_yaml(path.read_text(encoding="utf-8")) if path.is_file() else {}
    definitions = compose.get("services", {}) if isinstance(compose, dict) else {}
    return sorted(name for name, spec in definitions.items() if not (spec or {}).get("profiles"))


def _migrate(
    ctx: UpgradeContext, started: Sequence[str], profiles: Sequence[str]
) -> list[dict[str, Any]]:
    """Run every registered migration against the stopped stack.

    Only the stores a migration needs (``requires``) are started, through the
    project's upgraded CLI, so no writer sees a half-migrated store. Migrations
    for a service the upgrade will not start are skipped: that service is not
    part of this stack.
    """
    assert ctx.stack is not None
    stack = ctx.stack
    outcomes: list[dict[str, Any]] = []
    due: list[UpgradeMigration] = []
    for migration in ctx.get_migrations():
        if migration.service in started:
            due.append(migration)
        else:
            outcomes.append({"id": migration.id, "outcome": "skipped: service not in this stack"})
    stores = list(dict.fromkeys(name for migration in due for name in migration.requires))
    if stores:
        _checked(
            ctx,
            _project_phlo(ctx, "services", "start", "--service", ",".join(stores)),
            f"starting {', '.join(stores)} for migrations",
            timeout=1800,
        )
        unhealthy = stack.wait_healthy(stores, HEALTH_TIMEOUT_SECONDS)
        if unhealthy:
            raise UpgradeError(
                "stores needed for migrations did not become healthy: "
                + ", ".join(sorted(unhealthy))
            )
    for migration in due:
        outcomes.append(_run_migration(ctx, migration, profiles))
    return outcomes


def _run_migration(
    ctx: UpgradeContext, migration: UpgradeMigration, profiles: Sequence[str]
) -> dict[str, Any]:
    assert ctx.stack is not None
    if migration.check is not None:
        checked = ctx.stack.run_oneoff(migration.service, migration.check, profiles)
        if checked.returncode == 0:
            return {"id": migration.id, "outcome": "already compatible"}
        if checked.returncode != 1:
            raise UpgradeError(
                f"checking migration {migration.id} failed (exit {checked.returncode}):\n"
                f"{checked.tail()}"
            )
    ctx.report(f"Applying migration {migration.id}: {migration.description}")
    applied = ctx.stack.run_oneoff(migration.service, migration.apply, profiles)
    if applied.returncode != 0:
        raise UpgradeError(
            f"migration {migration.id} failed (exit {applied.returncode}):\n{applied.tail()}"
        )
    if migration.check is not None:
        rechecked = ctx.stack.run_oneoff(migration.service, migration.check, profiles)
        if rechecked.returncode != 0:
            raise UpgradeError(f"migration {migration.id} ran but its check still fails")
    return {"id": migration.id, "outcome": "applied"}


def _verify(ctx: UpgradeContext, journal: UpgradeJournal) -> None:
    assert ctx.stack is not None
    expected = journal.running_services or list(ctx.stack.running_services())
    expected = [name for name in expected if name not in journal.broken_before]
    unhealthy = ctx.stack.wait_healthy(expected, HEALTH_TIMEOUT_SECONDS)
    if unhealthy:
        raise UpgradeError(_down(ctx, unhealthy))
    if journal.table_counts is None:
        return
    after = ctx.stack.table_counts()
    if after is None:
        raise UpgradeError("could not count table rows after the upgrade")
    # More rows are no loss: a scheduled run may have loaded some since the services started,
    # and going back to the backup would throw those away.
    lost = [
        f"{table}: {rows} rows before, {after.get(table, 'missing')} after"
        for table, rows in sorted(journal.table_counts.items())
        if after.get(table, -1) < rows
    ]
    if lost:
        raise UpgradeError("tables lost rows during the upgrade:\n- " + "\n- ".join(lost))


# --------------------------------------------------------------------------- in place


METADATA_MIGRATION_SUFFIX = ".metadata-schema"


def _metadata_migrations(ctx: UpgradeContext) -> list[UpgradeMigration]:
    """The metadata-schema migrations of images this stack runs."""
    assert ctx.stack is not None
    in_stack = set(_services_to_start(ctx.root, ctx.stack.running_services()))
    found = [
        migration
        for migration in ctx.get_migrations()
        if migration.id.endswith(METADATA_MIGRATION_SUFFIX) and migration.service in in_stack
    ]
    if not found:
        raise UpgradeError(
            "no service in this stack runs the metadata schema migration",
            hint="start the stack with `phlo services start` and try again",
        )
    return found


def _ensure_stores(ctx: UpgradeContext, stores: Sequence[str]) -> None:
    assert ctx.stack is not None
    missing = [name for name in stores if name not in ctx.stack.running_services()]
    if missing:
        _checked(
            ctx,
            _project_phlo(ctx, "services", "start", "--service", ",".join(missing)),
            f"starting {', '.join(missing)}",
            timeout=1800,
        )
    unhealthy = ctx.stack.wait_healthy(list(stores), HEALTH_TIMEOUT_SECONDS)
    if unhealthy:
        raise UpgradeError("did not become healthy: " + ", ".join(sorted(unhealthy)))


def _check_metadata(ctx: UpgradeContext, migration: UpgradeMigration) -> tuple[int, dict[str, Any]]:
    assert ctx.stack is not None and migration.check is not None
    profiles = ctx.stack.profiles_for([migration.service])
    result = ctx.stack.run_oneoff(migration.service, migration.check, profiles)
    lines = [line for line in result.stdout.splitlines() if line.strip().startswith("{")]
    if result.returncode not in (0, 1) or not lines:
        raise UpgradeError(
            f"checking the metadata schema in {migration.service} failed:\n{result.tail()}"
        )
    return result.returncode, json.loads(lines[-1])


def metadata_schema_status(ctx: UpgradeContext) -> dict[str, Any]:
    """Report the metadata database schema of the installed release, changing nothing."""
    _require_project(ctx.root)
    return _metadata_status(ctx, _metadata_migrations(ctx))


def _metadata_status(ctx: UpgradeContext, migrations: Sequence[UpgradeMigration]) -> dict[str, Any]:
    _ensure_stores(ctx, list(dict.fromkeys(n for m in migrations for n in m.requires)))
    components: dict[str, dict[str, Any]] = {}
    for migration in migrations:
        _, status = _check_metadata(ctx, migration)
        for item in status.get("components", []):
            components.setdefault(item["component"], item)
    listed = [components[name] for name in sorted(components)]
    return {"state": overall_state(listed), "components": listed}


def migrate_metadata_schema(ctx: UpgradeContext) -> dict[str, Any]:
    """Apply pending metadata migrations of the installed release, writers stopped.

    For a project whose packages are already on the new release (``uv sync``
    instead of ``phlo upgrade apply``). Backs up first, stops the stack, runs
    the migration against the database alone and starts what was running.
    """
    _require_project(ctx.root)
    assert ctx.stack is not None
    # Reading the schema starts the database, and a stack that was stopped then looks as if
    # it had only that one service, so note what it runs first.
    migrations = _metadata_migrations(ctx)
    running = sorted(ctx.stack.running_services())
    status = _metadata_status(ctx, migrations)
    if status.get("state") == "current":
        return {"state": "current", "backup_id": None, "status": status}
    with _alone(ctx.root):
        return _migrate_metadata_locked(ctx, migrations, running)


def _migrate_metadata_locked(
    ctx: UpgradeContext, migrations: Sequence[UpgradeMigration], running: Sequence[str]
) -> dict[str, Any]:
    assert ctx.stack is not None and ctx.backups is not None
    profiles = list(ctx.stack.profiles_for(running))
    ctx.report("Backing up the lakehouse")
    backup_id = ctx.backups.create(ctx.root, reason="before metadata schema migration")
    ctx.report("Stopping the stack")
    _stop(ctx, profiles)
    try:
        _ensure_stores(ctx, list(dict.fromkeys(n for m in migrations for n in m.requires)))
        outcome = [_run_migration(ctx, migration, profiles) for migration in migrations]
    except Exception as exc:
        raise UpgradeError(
            f"{exc}",
            hint=f"the migration runs in one transaction, so the database is unchanged; "
            f"backup {backup_id} was taken first. The stack was left stopped.",
        ) from exc
    if running:
        ctx.report("Starting the stack again")
        _start(ctx, profiles)
        unhealthy = ctx.stack.wait_healthy(running, HEALTH_TIMEOUT_SECONDS)
        if unhealthy:
            raise UpgradeError(
                "services did not become healthy after the migration: "
                + ", ".join(sorted(unhealthy)),
                hint=f"backup {backup_id} was taken before the migration",
            )
    else:
        _stop(ctx, profiles)
    return {"state": "applied", "backup_id": backup_id, "outcome": outcome}


# --------------------------------------------------------------------------- rollback


def rollback_upgrade(ctx: UpgradeContext, token: str, *, confirm: str) -> UpgradeJournal:
    """Return the project to the packages, files and data it had before ``token``."""
    # Rollback restores the pre-upgrade phlo.yaml, possibly an older format.
    with read_older_format_in_memory():
        return _rollback_upgrade(ctx, token, confirm=confirm)


def _rollback_upgrade(ctx: UpgradeContext, token: str, *, confirm: str) -> UpgradeJournal:
    root = ctx.root
    plan = load_plan(root, token)
    _require_driver(ctx, plan.target)
    if confirm != plan.token:
        raise UpgradeError(
            "rollback needs --confirm with the upgrade token",
            hint="it discards everything written since the upgrade started",
        )
    journal = load_journal(root, plan.token)
    if journal is None or journal.state in {"planned", "aborted", "rolled_back"}:
        state = journal.state if journal else "planned"
        raise UpgradeError(f"upgrade {plan.token} is {state}; there is nothing to roll back")
    with _alone(root):
        run = _Run(ctx, plan, journal)
        try:
            _rollback(run)
        except Exception as exc:
            journal.state = "rollback_failed"
            journal.error = f"{journal.reason}{_ROLLBACK_SAID}{exc}".strip()
            run.save()
            raise _as_upgrade_error(exc, "the backup and file snapshot are intact") from exc
    return journal


def _rollback(run: _Run) -> None:
    ctx, plan, journal = run.ctx, run.plan, run.journal
    assert ctx.stack is not None and ctx.backups is not None
    steps.no_way_back()
    run.step("rollback-stop", "Stopping the stack")
    ctx.stack.stop_all()
    run.step("rollback-files", "Restoring the package lock and generated files")
    _restore_snapshot(run)
    run.step("rollback-packages", f"Reinstalling phlo {plan.from_version}")
    _checked(ctx, _uv(ctx, "sync", "--frozen"), "reinstalling the previous packages", timeout=1800)
    if journal.backup_id:
        run.step("rollback-data", f"Restoring backup {journal.backup_id}")
        options: dict[str, Any] = {}
        for service in journal.reloading:
            options.update(ctx.get_reloads()[service].restore_options)
        ctx.backups.restore(ctx.root, journal.backup_id, options=options)
    if journal.running_services:
        run.step("rollback-start", f"Starting the phlo {plan.from_version} stack")
        _start_again(run)
    else:
        ctx.stack.stop_all()
    journal.state = "rolled_back"
    journal.error = journal.reason or None
    run.save()


def _start_again(run: _Run) -> None:
    """Start the stack that was put back.

    Its files and data are in place by now, so a service that does not start is
    named and does not make going back a failure, unless nothing starts.
    """
    ctx, journal = run.ctx, run.journal
    assert ctx.stack is not None
    expected = [name for name in journal.running_services if name not in journal.broken_before]
    try:
        _start(ctx, journal.profiles, journal.broken_before)
    except UpgradeError as exc:
        if set(ctx.stack.wait_healthy(expected, 0)) == set(expected):
            raise
        journal.not_started = [
            name for name in _not_serving(ctx.stack) if name not in journal.broken_before
        ]
        ctx.report(str(exc))
    if not journal.not_started:
        _verify(ctx, journal)


# --------------------------------------------------------------------------- defaults


class ComposeStack:
    """Observe and drive the project's Compose stack through the container backend."""

    def __init__(self, root: Path, run: Runner) -> None:
        self.root = root
        self.run = run

    def _backend(self):
        from phlo.infrastructure.container_backend import select_project_container_backend

        return select_project_container_backend()

    def _project_name(self) -> str:
        from phlo.infrastructure.utils import stack_name

        config = read_project_document(self.root)
        return stack_name(config.get("name"), self.root)

    def _containers(self):
        return self._backend().list_project_containers(self._project_name())

    def running_services(self) -> tuple[str, ...]:
        return tuple(
            sorted({item.service for item in self._containers() if item.state == "running"})
        )

    def restarting_services(self) -> tuple[str, ...]:
        """The services whose container stopped with an error and is started once more."""
        return tuple(
            sorted({item.service for item in self._containers() if item.state == "restarting"})
        )

    def created_services(self) -> tuple[str, ...]:
        """Every service with a container, finished setup jobs included."""
        statuses = self._backend().project_service_statuses(
            self._project_name(), deadline=time.monotonic() + 30
        )
        return tuple(sorted({item.service for item in statuses}))

    def profiles_for(self, services: Sequence[str]) -> tuple[str, ...]:
        compose = load_yaml(
            (self.root / ".phlo" / "docker-compose.yml").read_text(encoding="utf-8")
        )
        definitions = compose.get("services", {}) if isinstance(compose, dict) else {}
        profiles = {
            profile
            for service in services
            for profile in (definitions.get(service) or {}).get("profiles", [])
        }
        return tuple(sorted(profiles))

    def stop_all(self) -> None:
        backend = self._backend()
        names = [item.name for item in backend.list_project_containers(self._project_name())]
        if names:
            result = self.run([backend.name, "stop", *names], cwd=self.root, timeout=600)
            if result.returncode != 0:
                raise UpgradeError(f"could not stop containers:\n{result.tail()}")

    def wait_healthy(self, services: Sequence[str], timeout: float) -> list[str]:
        from phlo.infrastructure.container_backend import wait_for_healthy_services

        return wait_for_healthy_services(self._backend(), self._project_name(), services, timeout)

    def _compose(self, profiles: Sequence[str], *args: str) -> list[str]:
        return [
            *self._backend().compose_base_cmd(
                phlo_dir=self.root / ".phlo",
                project_name=self._project_name(),
                profiles=tuple(profiles),
            ),
            *args,
        ]

    def run_oneoff(
        self, service: str, argv: Sequence[str], profiles: Sequence[str]
    ) -> CommandResult:
        # The new release's compose can bind directories the old one never
        # created (a migration runs before `phlo services start` would).
        try:
            prepare_runtime_directories(self.root / ".phlo", [service])
        except ValueError as exc:
            raise UpgradeError(str(exc)) from exc
        command = self._compose(profiles, "run", "--rm", "--no-deps", "-T", service, *argv)
        return self.run(command, cwd=self.root, timeout=1800)

    def build(self, services: Sequence[str]) -> CommandResult:
        """Build the services' images again; what did not change comes from the cache."""
        return self.run(self._compose((), "build", *services), cwd=self.root, timeout=3600)

    def stop_services(self, services: Sequence[str], profiles: Sequence[str]) -> None:
        if services:
            result = self.run(
                self._compose(profiles, "stop", *services), cwd=self.root, timeout=600
            )
            if result.returncode != 0:
                raise UpgradeError(f"could not stop {', '.join(services)}:\n{result.tail()}")

    def start_services(self, services: Sequence[str], profiles: Sequence[str]) -> None:
        if services:
            result = self.run(
                self._compose(profiles, "start", *services), cwd=self.root, timeout=600
            )
            if result.returncode != 0:
                raise UpgradeError(f"could not start {', '.join(services)}:\n{result.tail()}")

    def last_words(self, service: str) -> list[str]:
        logs = self._compose(
            self.profiles_for([service]), "logs", "--no-log-prefix", "--tail", "40", service
        )
        result = self.run(logs, cwd=self.root, timeout=60)
        if result.returncode != 0:
            return []
        lines = click.unstyle(f"{result.stdout}\n{result.stderr}").splitlines()
        # A service that keeps stopping says the same each time.
        said = dict.fromkeys(line.strip()[:300] for line in reversed(lines) if line.strip())
        return list(said)[:5][::-1]

    def exec(self, service: str, argv: Sequence[str]) -> CommandResult:
        backend = self._backend()
        container = next(
            (
                item.name
                for item in backend.list_project_containers(self._project_name())
                if item.service == service and item.state == "running"
            ),
            None,
        )
        if container is None:
            return CommandResult(125, "", f"service {service} is not running")
        command = backend.container_exec_cmd(container_name=container, command=list(argv))
        return self.run(command, cwd=self.root, timeout=1800)

    def _service_container(self, engine: str, project: str, service: str) -> str | None:
        """Name a Compose service's container, running or stopped, or None.

        Docker Compose and podman-compose label containers differently, so both
        label schemes are tried.
        """
        for scheme in ("com.docker.compose", "io.podman.compose"):
            listed = self.run(
                [
                    engine,
                    "ps",
                    "--all",
                    "--filter",
                    f"label={scheme}.project={project}",
                    "--filter",
                    f"label={scheme}.service={service}",
                    "--format",
                    "{{.Names}}",
                ],
                cwd=self.root,
            )
            if listed.returncode != 0:
                raise UpgradeError(f"could not list {service} containers:\n{listed.tail()}")
            names = listed.stdout.split()
            if names:
                return names[0]
        return None

    def adopt(self, adoption: DataAdoption) -> bool:
        """Copy ``adoption.path`` out of the service's container onto its new volume.

        Returns False, changing nothing, when the volume already exists or the
        service has no container, running or stopped.
        """
        backend = self._backend()
        engine = backend.name
        project = self._project_name()
        volume = f"{project}_{adoption.volume}"
        if self.run([engine, "volume", "inspect", volume], cwd=self.root).returncode == 0:
            return False
        # A stopped container still holds its data, so look at every state.
        container = self._service_container(engine, project, adoption.service)
        if container is None:
            return False
        # The volume does not exist yet, so anything mounted at the path (an
        # anonymous volume, a bind mount) is a source to copy, not the target.
        inspected = self.run(
            [engine, "inspect", "--format", "{{.Config.Image}}", container], cwd=self.root
        )
        if inspected.returncode != 0:
            raise UpgradeError(f"could not inspect {container}:\n{inspected.tail()}")
        image = inspected.stdout.strip()
        # Not every service image ships tar (Elasticsearch's does not); the
        # stack's PostgreSQL image does, as lakehouse backups rely on.
        postgres = self._service_container(engine, project, "postgres")
        if postgres is not None:
            helper = self.run(
                [engine, "inspect", "--format", "{{.Config.Image}}", postgres], cwd=self.root
            )
            if helper.returncode == 0 and helper.stdout.strip():
                image = helper.stdout.strip()
        # A consistent copy needs the service stopped; its container stays.
        stopped = self.run([engine, "stop", container], cwd=self.root, timeout=600)
        if stopped.returncode != 0:
            raise UpgradeError(f"could not stop {container}:\n{stopped.tail()}")
        created = self.run(
            [
                engine,
                "volume",
                "create",
                "--label",
                f"com.docker.compose.project={project}",
                "--label",
                f"com.docker.compose.volume={adoption.volume}",
                volume,
            ],
            cwd=self.root,
        )
        if created.returncode != 0:
            raise UpgradeError(f"could not create volume {volume}:\n{created.tail()}")
        # The archive's "./" entry carries the directory's own owner and mode onto
        # the volume root; running as root keeps every owner.
        source = subprocess.Popen(
            [engine, "cp", f"{container}:{adoption.path.rstrip('/')}/.", "-"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        copied = False
        # Named, so a copy interrupted on this side can still be stopped.
        helper_name = f"{project}-adopt-{adoption.volume}"
        try:
            target = subprocess.run(
                [
                    engine,
                    "run",
                    "--rm",
                    "--name",
                    helper_name,
                    "-i",
                    "--network",
                    "none",
                    "--user",
                    "0:0",
                    "--entrypoint",
                    "tar",
                    "-v",
                    f"{volume}:/volume",
                    image,
                    "-C",
                    "/volume",
                    "-xpf",
                    "-",
                ],
                stdin=source.stdout,
                capture_output=True,
                timeout=3600,
                check=False,
            )
            assert source.stdout is not None
            source.stdout.close()
            source_error = source.stderr.read() if source.stderr else b""
            copied = source.wait(timeout=60) == 0 and target.returncode == 0
            if not copied:
                raise UpgradeError(
                    f"could not move {adoption.description} onto the {adoption.volume} volume:\n"
                    + (source_error or target.stderr).decode(errors="replace")[-2000:]
                )
        finally:
            if not copied:
                # Leave no half-filled volume behind, whatever stopped the copy:
                # the next attempt starts again.
                if source.poll() is None:
                    source.kill()
                    source.wait()
                self.run([engine, "rm", "--force", helper_name], cwd=self.root)
                removed = self.run([engine, "volume", "rm", volume], cwd=self.root)
                if removed.returncode != 0:
                    raise UpgradeError(
                        f"{adoption.description} was only partly copied and the {volume} "
                        f"volume could not be removed; remove it with `{engine} volume rm "
                        f"{volume}` before upgrading again:\n{removed.tail()}"
                    )
        return True

    def table_counts(self) -> dict[str, int] | None:
        """Row counts of the tables running services can count; None when none can."""
        running = set(self.running_services())
        checks = [
            (name, policy.row_check)
            for name, policy in sorted(declared_upgrade_policies().items())
            if policy.row_check is not None and name in running
        ]
        if not checks:
            return None
        counts: dict[str, int] = {}
        for service, check in checks:
            for table in self._query(service, check.command, check.tables):
                schema, name = table.split(".", 1)
                quoted = ".".join('"' + part.replace('"', '""') + '"' for part in (schema, name))
                rows = self._query(service, check.command, check.count.replace("{table}", quoted))
                key = f"{service}:{table}" if len(checks) > 1 else table
                counts[key] = int(rows[0])
        return counts

    def _query(self, service: str, command: Sequence[str], sql: str) -> list[str]:
        result = self.exec(service, [*command, sql])
        if result.returncode != 0:
            raise UpgradeError(f"{service} query failed:\n{result.tail()}")
        return [line for line in result.stdout.splitlines() if line.strip()]


class PhloBackups:
    """Lakehouse backups from :mod:`phlo.backup`."""

    def __init__(self, progress: Callable[[str], None] = lambda message: None) -> None:
        self.progress = progress

    def create(self, root: Path, reason: str) -> str:
        module = self._module()
        # Each caller stops the services next. Started in between, they could write what
        # the backup does not hold.
        made = module.create_backup(root, reason=reason, progress=self.progress, restart=False)
        return made.backup_id

    def restore(
        self, root: Path, backup_id: str, *, options: Mapping[str, Any] | None = None
    ) -> None:
        self._module().restore_backup(
            root,
            backup_id,
            confirm=backup_id,
            restart=False,
            progress=self.progress,
            **(options or {}),
        )

    def steps(self, *, running: bool) -> list[str]:
        return self._module().steps_of_backup(running=running, restart=False)

    def reload(self, root: Path, backup_id: str, reload: DataReload) -> dict[str, Any]:
        return reload.reload(root, backup_id, self.progress)

    @staticmethod
    def _module():
        return importlib.import_module("phlo.backup")
