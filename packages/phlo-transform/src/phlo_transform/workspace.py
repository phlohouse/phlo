"""Discovery and typed parsing of phlo-transform workspaces.

A workspace is a directory containing ``phlo.toml``; the CLI owns discovery,
SQL compilation, and dependency resolution. This module only locates the
workspace, runs ``list --json``, and exposes the report as typed records so
the asset provider never parses SQL itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from graphlib import TopologicalSorter
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.registry import assets_read_through
from phlo.config.workspace_files import read_workspace_document
from phlo.exceptions import PhloCapabilitySetupError
from phlo.logging import get_logger
from phlo.pipeline_validation import cron_problems
from phlo.project_layout import CHECKS, DOMAINS

from phlo_transform.binary import find_binary, require_binary, run_json

if TYPE_CHECKING:
    from phlo_transform.settings import TransformSettings

logger = get_logger(__name__)

WORKSPACE_MARKER = "phlo.toml"
_PROVIDER_TABLES = ("sources", "schedules")
_SKIPPED_PARTS = {".phlo", ".venv", "dbt_packages", "node_modules", "target"}


@dataclass(frozen=True, slots=True)
class WorkspaceModel:
    """One compiled model from ``phlo-transform list``."""

    id: str
    name: str
    namespace: str
    materialization: str
    target: str
    version: str
    path: str | None
    tags: tuple[str, ...]
    depends_on: tuple[str, ...]
    sources: tuple[str, ...]
    incremental_strategy: str | None = None
    incremental_columns: tuple[str, ...] = ()
    key: tuple[str, ...] = ()
    owner: str | None = None
    # Why the engine cannot build the model as it is written.
    problem: str | None = None

    @property
    def partition_column(self) -> str | None:
        """Return the date column of a model that runs one day at a time.

        The engine runs single partitions only for ``@incremental
        partition=<column>`` models with exactly one column, so those become
        daily-partitioned assets and every other model stays unpartitioned.
        """

        if self.incremental_strategy == "partition" and len(self.incremental_columns) == 1:
            return self.incremental_columns[0]
        return None

    @property
    def relation(self) -> str | None:
        """The ``schema.table`` this model builds, or None when it builds none to query.

        A name that needs quoting is left out: readers use this one unquoted.
        """

        relation = ".".join(self.target.split(".")[-2:])
        plain = re.fullmatch(r"[A-Za-z_]\w*\.[A-Za-z_]\w*", relation, re.ASCII)
        return relation if plain and self.materialization != "ephemeral" else None

    @property
    def leaf_name(self) -> str:
        """Return the final dotted name segment."""

        return self.name.rsplit(".", 1)[-1]

    @property
    def group(self) -> str:
        """Return the pipeline or namespace that owns the model."""

        return self.namespace or "transform"


@dataclass(frozen=True, slots=True)
class WorkspaceTest:
    """One workspace test and what it reads.

    A test without ``targets`` reads only sources. The engine runs it before the
    models that read them, and builds none of those when it fails. Rows that
    break a test that ``warns`` stop nothing.
    """

    id: str
    name: str
    targets: tuple[str, ...]
    sources: tuple[str, ...] = ()
    warns: bool = False
    # Why the engine cannot run it, such as a typing mistake. It is then a failed check.
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class TransformWorkspace:
    """A discovered workspace and its compiled model graph."""

    root: Path
    binary: Path
    models: tuple[WorkspaceModel, ...]
    tests: tuple[WorkspaceTest, ...]
    sources: tuple[str, ...]
    source_assets: dict[str, str] = field(default_factory=dict)
    schedules: dict[str, str] = field(default_factory=dict)
    # What is wrong with the workspace itself, not with one model or test. Nothing runs until it is fixed.
    problems: tuple[str, ...] = ()
    _broken_behind: dict[str, str] = field(init=False, repr=False, compare=False)
    _tests_of: dict[str, tuple[WorkspaceTest, ...]] = field(init=False, repr=False, compare=False)
    _built_before: dict[str, tuple[str, ...]] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Give each test to one model, which is built after the others that it reads.

        A test that reads only sources goes to the first model that reads one of them.
        """

        named = {model.name: model for model in self.models}
        depends_on = {model.name: model.depends_on for model in self.models}
        depth: dict[str, int] = {}
        reads: dict[str, set[str]] = {}
        broken_behind: dict[str, str] = {}
        for name in TopologicalSorter(depends_on).static_order():
            parents = depends_on.get(name, ())
            depth[name] = max((depth[dep] + 1 for dep in parents), default=0)
            if (model := named.get(name)) is None:
                continue
            reads[name] = set(model.sources)
            for dep in parents:
                if dep in named and named[dep].materialization == "ephemeral":
                    reads[name] |= reads[dep]
            behind = next((broken_behind[dep] for dep in parents if dep in broken_behind), None)
            if broken := name if model.problem else behind:
                broken_behind[name] = broken
        object.__setattr__(self, "_broken_behind", broken_behind)

        def order(name: str) -> tuple[bool, int, str]:
            # A model that can be built does not wait for one that cannot.
            return name in broken_behind, depth.get(name, 0), name

        tests_of: dict[str, tuple[WorkspaceTest, ...]] = {}
        for test in self.tests:
            readers = [
                name
                for name, sources in reads.items()
                if sources.intersection(test.sources) and named[name].materialization != "ephemeral"
            ]
            if test.targets:
                owner = max(test.targets, key=order)
            elif readers:
                owner = min(readers, key=order)
            else:
                continue
            tests_of[owner] = (*tests_of.get(owner, ()), test)
        object.__setattr__(self, "_tests_of", tests_of)
        # Every step leads to a later model in that order, so they cannot form a circle.
        built_before = {
            model.name: tuple(
                sorted(
                    {
                        *model.depends_on,
                        *(name for test in tests_of.get(model.name, ()) for name in test.targets),
                    }
                    - {model.name}
                )
            )
            for model in self.models
        }
        object.__setattr__(self, "_built_before", built_before)

    contracts: dict[str, dict[str, str | None]] = field(default_factory=dict)

    def cron_for(self, model_name: str) -> str | None:
        """Return the cron the project gives a model; the last pattern that fits decides."""

        fitting = [
            cron for pattern, cron in self.schedules.items() if fnmatchcase(model_name, pattern)
        ]
        return fitting[-1] if fitting else None

    def assets_behind(self, source: str) -> list[str]:
        """Return the assets that write a source table: the one the project names, or
        else every asset that declares it writes the table."""

        named = self.source_assets.get(source)
        return [named] if named else assets_read_through(source)

    def model(self, name: str) -> WorkspaceModel | None:
        """Return a model by logical name."""

        return next((model for model in self.models if model.name == name), None)

    def built_before(self, model_name: str) -> tuple[str, ...]:
        """Return the models that have to be there first: for its SQL, and for its tests."""

        return self._built_before.get(model_name, ())

    def why_not_built(self, model_name: str) -> str | None:
        """Return why the engine cannot build a model, or None when it can.

        It is broken itself, or it reads one that is, directly or through others.
        """

        broken = self._broken_behind.get(model_name)
        if broken is None:
            return None
        found = self.model(broken)
        problem = f"cannot be built: {found.problem if found else 'it is not known'}"
        if broken == model_name:
            return f"{model_name} {problem}"
        return f"{model_name} reads {broken}, which {problem}"

    def tests_for(self, model_name: str) -> tuple[WorkspaceTest, ...]:
        """Return the tests that are checks of a model."""

        return self._tests_of.get(model_name, ())

    def test_sql(self, test: WorkspaceTest) -> str | None:
        """Return the query behind a test, or None when phlo-transform wrote it."""

        *folders, name = test.name.split(".")
        places = [self.root.joinpath("tests", *folders)]
        if folders:  # A domain's own check is named after it.
            domain, *further = folders
            places.append(self.root.joinpath(DOMAINS, domain, CHECKS, *further))
        paths = (place / f"{name}.sql" for place in places)
        return next((path.read_text(encoding="utf-8") for path in paths if path.is_file()), None)


def _is_candidate(path: Path) -> bool:
    return not _SKIPPED_PARTS.intersection(path.parts)


def discover_workspaces(project_root: Path) -> list[Path]:
    """Return candidate workspace roots in deterministic precedence order."""

    candidates: list[Path] = []
    for relative in (Path("transforms"), Path()):
        marker = project_root / relative / WORKSPACE_MARKER
        if marker.is_file():
            candidates.append(marker.parent)
    for pattern in ("domains/**/" + WORKSPACE_MARKER, "transforms/**/" + WORKSPACE_MARKER):
        for marker in sorted(
            project_root.glob(pattern),
            key=lambda path: (len(path.parts), str(path)),
        ):
            if not _is_candidate(marker):
                continue
            if any(
                marker.parent == candidate or marker.parent.is_relative_to(candidate)
                for candidate in candidates
            ):
                continue
            candidates.append(marker.parent)
    return candidates


def find_workspace(project_root: Path, settings: TransformSettings) -> Path | None:
    """Resolve the configured workspace, or None when the project has none.

    More than one workspace is an error rather than a silent pick: a project
    with two native workspaces needs ``PHLO_TRANSFORM_ROOT`` because model
    names and targets can collide across them.
    """

    if settings.root:
        configured = Path(settings.root).expanduser()
        root = configured if configured.is_absolute() else project_root / configured
        root = root.resolve()
        if not (root / WORKSPACE_MARKER).is_file():
            raise PhloCapabilitySetupError(
                capability="transform",
                required=True,
                message=f"PHLO_TRANSFORM_ROOT does not contain {WORKSPACE_MARKER}: {root}",
                suggestions=["Point PHLO_TRANSFORM_ROOT at a phlo-transform workspace"],
            )
        return root

    candidates = discover_workspaces(project_root)
    if not candidates:
        return None
    if len(candidates) > 1:
        listed = ", ".join(str(path.relative_to(project_root)) for path in candidates)
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=f"multiple phlo-transform workspaces found: {listed}",
            suggestions=[
                "Set PHLO_TRANSFORM_ROOT to the workspace that owns the transform graph",
            ],
        )
    return candidates[0]


def load_source_assets(root: Path) -> dict[str, str]:
    """Read which asset writes a source table, where the project says so itself.

    An asset that loads a table declares it, so most projects need no entry.
    ``[phlo_transform.sources]`` is for a table whose writer phlo cannot know,
    such as an asset defined straight in the orchestrator. It maps the source
    (``raw.orders``) to that asset's key and wins over what assets declare. The
    engine ignores it.
    """

    sources = _provider_table(root, "sources")
    if wrong := [source for source, asset in sources.items() if not isinstance(asset, str)]:
        raise _unusable(
            root,
            "sources",
            [f"{source}: name the asset in quotes" for source in wrong],
            'Write a line such as "raw.orders" = "my_asset", with the table in quotes too',
        )
    return dict(sources)


def _unusable(
    root: Path, table: str, problems: list[str], suggestion: str
) -> PhloCapabilitySetupError:
    return PhloCapabilitySetupError(
        capability="transform",
        required=True,
        message=f"[phlo_transform.{table}] in {root / WORKSPACE_MARKER} cannot be used: "
        + "; ".join(problems),
        suggestions=[suggestion],
    )


def load_contracts(
    root: Path, models: tuple[WorkspaceModel, ...]
) -> dict[str, dict[str, str | None]]:
    """The columns, with their types, that each model with an enforced contract promises."""

    entries = _document(root).get("model")
    if not isinstance(entries, dict):
        return {}
    found: dict[str, dict[str, str | None]] = {}
    for model in models:
        # The engine reads the name with its dots or with underscores for them.
        parts = [
            entries.get(name) for name in dict.fromkeys([model.name, model.name.replace(".", "_")])
        ]
        settings = [part for part in parts if isinstance(part, dict)]
        contracts = [
            part["contract"] for part in settings if isinstance(part.get("contract"), dict)
        ]
        if not any(contract.get("enforced") is True for contract in contracts):
            continue
        found[model.name] = {
            str(name): str(column["type"])
            if isinstance(column, dict) and column.get("type")
            else None
            for part in settings
            for name, column in (part.get("columns") or {}).items()
        }
    return found


def _document(root: Path) -> dict[str, Any]:
    """``phlo.toml`` with its other files, or nothing when they cannot be read."""

    try:
        return read_workspace_document(root)
    except (OSError, ValueError) as exc:
        logger.warning(
            "phlo_transform_workspace_config_unreadable",
            path=str(root / WORKSPACE_MARKER),
            error=str(exc),
        )
        return {}


def _provider_table(root: Path, name: str) -> dict[str, Any]:
    """Return ``[phlo_transform.<name>]`` from ``phlo.toml``, which the engine ignores."""

    section = _document(root).get("phlo_transform")
    if isinstance(section, dict) and (unknown := sorted(section.keys() - _PROVIDER_TABLES)):
        raise _unusable(
            root,
            unknown[0],
            ["nothing reads it"],
            f"phlo reads {' and '.join(f'[phlo_transform.{known}]' for known in _PROVIDER_TABLES)}",
        )
    table = section.get(name) if isinstance(section, dict) else None
    return table if isinstance(table, dict) else {}


def load_schedules(root: Path, models: tuple[WorkspaceModel, ...]) -> dict[str, str]:
    """Read which models are rebuilt on a schedule from ``phlo.toml``.

    ``[phlo_transform.schedules]`` maps a model name or a pattern (``gold.*``)
    to a cron expression. An entry that would never start anything is refused.
    """

    schedules = _provider_table(root, "schedules")
    problems: list[str] = []
    for pattern, cron in schedules.items():
        if not isinstance(cron, str):
            problems.append(f"{pattern}: a schedule is a cron expression in quotes")
        else:
            problems += [f"{pattern}: {problem}" for problem in cron_problems(cron)]
        if not any(fnmatchcase(model.name, pattern) for model in models):
            problems.append(f"{pattern}: no model has a name like this")
    if problems:
        raise _unusable(root, "schedules", problems, 'Write a line such as "gold.*" = "0 6 * * *"')
    return {str(pattern): str(cron) for pattern, cron in schedules.items()}


def _parse_models(payload: dict) -> tuple[WorkspaceModel, ...]:
    models: list[WorkspaceModel] = []
    for raw in payload.get("models") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not name:
            continue
        incremental = raw.get("incremental")
        incremental = incremental if isinstance(incremental, dict) else {}
        columns = incremental.get("columns")
        key = raw.get("key")
        models.append(
            WorkspaceModel(
                id=str(raw.get("id") or f"model://{name}"),
                name=name,
                namespace=str(raw.get("namespace") or name.rsplit(".", 1)[0]),
                materialization=str(raw.get("materialization") or "table"),
                target=str(raw.get("target") or name),
                version=str(raw.get("version") or ""),
                path=str(raw["path"]) if raw.get("path") else None,
                tags=tuple(str(tag) for tag in raw.get("tags") or []),
                depends_on=tuple(str(dep) for dep in raw.get("depends_on") or []),
                sources=tuple(str(source) for source in raw.get("sources") or []),
                incremental_strategy=(
                    str(incremental["strategy"]) if incremental.get("strategy") else None
                ),
                incremental_columns=(
                    tuple(str(column) for column in columns) if isinstance(columns, list) else ()
                ),
                key=tuple(str(column) for column in key) if isinstance(key, list) else (),
                owner=str(raw["owner"]) if raw.get("owner") else None,
                problem=str(raw["problem"]) if raw.get("problem") else None,
            )
        )
    # Broken models can form a circle, which no order of assets can hold.
    broken = {model.name for model in models if model.problem}
    return tuple(
        replace(model, depends_on=tuple(dep for dep in model.depends_on if dep not in broken))
        if model.problem
        else model
        for model in models
    )


def _parse_tests(payload: dict) -> tuple[WorkspaceTest, ...]:
    tests: list[WorkspaceTest] = []
    for raw in payload.get("tests") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not name:
            continue
        tests.append(
            WorkspaceTest(
                id=str(raw.get("id") or f"test://{name}"),
                name=name,
                targets=tuple(str(target) for target in raw.get("targets") or []),
                sources=tuple(str(source) for source in raw.get("sources") or []),
                warns=bool(raw.get("warns")),
                problem=str(raw["problem"]) if raw.get("problem") else None,
            )
        )
    return tuple(tests)


def reported_errors(payload: dict[str, Any], *, of_parts: bool = True) -> list[str]:
    """What the engine found wrong with a workspace, each with its file or model.

    Without ``of_parts``, only what is not the fault of one model or test.
    """
    found = (
        f"{item.get('path') or 'workspace'}: {item.get('message')}"
        for item in payload.get("diagnostics") or ()
        if isinstance(item, dict)
        and item.get("severity") == "error"
        and (of_parts or not (item.get("models") or item.get("test")))
    )
    # A column that is used twice in a model is reported twice, in the same words.
    said = [str(payload["error"])] if payload.get("error") else []
    return list(dict.fromkeys([*said, *found]))


def _warn_of_what_does_not_run(workspace: TransformWorkspace) -> None:
    if workspace.problems:
        logger.warning("phlo_transform_workspace_has_errors", errors=list(workspace.problems))
    for model in workspace.models:
        if reason := workspace.why_not_built(model.name):
            logger.warning("phlo_transform_model_cannot_be_built", model=model.name, reason=reason)
    checks = {test.id for model in workspace.models for test in workspace.tests_for(model.name)}
    for test in workspace.tests:
        if test.problem:
            logger.warning("phlo_transform_test_cannot_run", test=test.name, reason=test.problem)
        elif test.id not in checks:
            logger.warning(
                "phlo_transform_test_has_no_model",
                test=test.name,
                reads=list(test.sources),
                hint="No model reads these. Run the test with: phlo transform test",
            )


def load_workspace(
    project_root: Path,
    settings: TransformSettings,
    *,
    require: bool = True,
) -> TransformWorkspace | None:
    """Return the compiled workspace, or None when discovery finds none.

    ``require`` distinguishes asset discovery (a missing workspace is a normal
    "provider not in use" state) from an explicit CLI command (which should
    explain how to create one).
    """

    root = find_workspace(project_root, settings)
    if root is None:
        return None
    binary = (
        require_binary(project_root, settings) if require else find_binary(project_root, settings)
    )
    if binary is None:
        return None
    payload, invocation = run_json(binary, ["list"], settings=settings, root=root)
    if payload is None or not invocation.ok:
        detail = ["; ".join(reported_errors(payload or {})[:5])]
        if not detail[0]:
            detail = (invocation.stderr or invocation.stdout).strip().splitlines()
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message=(
                "phlo-transform could not list the workspace"
                + (f": {detail[-1]}" if detail else "")
            ),
            suggestions=[
                "Fix what it names, then run: phlo transform check",
            ],
        )
    sources = tuple(
        str(raw.get("name"))
        for raw in payload.get("sources") or []
        if isinstance(raw, dict) and raw.get("name")
    )
    models = _parse_models(payload)
    workspace = TransformWorkspace(
        root=root,
        binary=binary,
        models=models,
        tests=_parse_tests(payload),
        sources=sources,
        source_assets=load_source_assets(root),
        schedules=load_schedules(root, models),
        problems=tuple(reported_errors(payload, of_parts=False)),
        contracts=load_contracts(root, models),
    )
    _warn_of_what_does_not_run(workspace)
    logger.debug(
        "phlo_transform_workspace_loaded",
        workspace_root=str(root),
        model_count=len(workspace.models),
        test_count=len(workspace.tests),
    )
    return workspace


__all__ = [
    "TransformWorkspace",
    "WORKSPACE_MARKER",
    "WorkspaceModel",
    "WorkspaceTest",
    "discover_workspaces",
    "find_workspace",
    "load_contracts",
    "load_schedules",
    "load_source_assets",
    "load_workspace",
]
