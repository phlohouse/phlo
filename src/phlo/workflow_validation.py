"""Provider-neutral validation of ingestion workflow files.

One shared check works for every installed ingestion provider: the workflow
file is imported in isolation, and the assets it registers with each
provider's asset retriever show which providers it uses. Each of those
providers then checks its own assets through
:meth:`IngestionProviderPlugin.check_workflow`, so an ingestion package
declares how its workflows are validated and core never names one.

Imported by phlo.cli.commands.workflow (``phlo workflow check``) and the
authoring API (``POST /api/v1/authoring/workflows/validate``).
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import itertools
import sys
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from phlo.capabilities.specs import NO_SCHEDULE
from phlo.plugins.base.ingestion_provider import (
    IngestionProviderPlugin,
    IngestionWorkflow,
    WorkflowFinding,
)

_module_counter = itertools.count()

# Allowed values for the five standard cron fields, in order.
_MONTHS = {
    name: number
    for number, name in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"),
        start=1,
    )
}
_WEEKDAYS = {
    name: number for number, name in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))
}
_CRON_FIELDS: tuple[tuple[str, int, int, dict[str, int]], ...] = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _WEEKDAYS),
)


class WorkflowValidationError(ValueError):
    """Raised when a workflow file has errors; ``check`` holds every finding."""

    def __init__(self, check: WorkflowCheck) -> None:
        self.check = check
        errors = "; ".join(finding.text() for finding in check.errors)
        super().__init__(f"Workflow validation failed for {check.path}: {errors}")


@dataclass(frozen=True)
class WorkflowCheck:
    """The outcome of checking one workflow file."""

    path: Path
    workflows: tuple[IngestionWorkflow, ...]
    findings: tuple[WorkflowFinding, ...]
    # The file is fine Python and loads nothing, such as one with schemas.
    no_workflow: bool = False

    @property
    def errors(self) -> tuple[WorkflowFinding, ...]:
        """Findings that make the workflow invalid."""
        return tuple(finding for finding in self.findings if finding.severity == "error")

    @property
    def warnings(self) -> tuple[WorkflowFinding, ...]:
        """Findings worth reviewing that do not block the workflow."""
        return tuple(finding for finding in self.findings if finding.severity == "warning")

    @property
    def valid(self) -> bool:
        """Whether the workflow has no errors."""
        return not self.errors

    @property
    def providers(self) -> tuple[str, ...]:
        """Ingestion providers the workflow file uses."""
        return tuple(workflow.provider for workflow in self.workflows)

    @property
    def asset_keys(self) -> tuple[str, ...]:
        """Asset keys the workflow file defines."""
        return tuple(asset.key for workflow in self.workflows for asset in workflow.assets)


def validate_workflow_file(path: Path | str) -> WorkflowCheck:
    """Check a workflow file and raise :class:`WorkflowValidationError` on errors."""
    check = check_workflow_file(path)
    if not check.valid:
        raise WorkflowValidationError(check)
    return check


def check_workflow_file(path: Path | str) -> WorkflowCheck:
    """Check one ingestion workflow file with every provider it uses.

    Never raises for problems in the file itself: they are returned as
    findings. A file is invalid when it cannot be imported, defines no
    ingestion asset with an installed provider, or a provider reports an error.
    """
    workflow_path = Path(path)
    if not workflow_path.is_file():
        return _failed(workflow_path, "File does not exist.")

    providers = _ingestion_providers()
    if not providers:
        return _failed(
            workflow_path,
            "No ingestion provider is installed, so no workflow can be defined. "
            "Install an ingestion package.",
        )

    before = {name: _asset_ids(plugin) for name, plugin in providers.items()}
    try:
        module = _import_workflow_module(workflow_path)
    except Exception as exc:
        return _failed(workflow_path, f"Could not import the workflow: {_describe(exc)}")

    workflows = tuple(
        IngestionWorkflow(
            path=workflow_path,
            provider=name,
            module=module,
            assets=tuple(
                asset for asset in _assets(plugin) if id(asset) not in before.get(name, set())
            ),
        )
        for name, plugin in sorted(providers.items())
    )
    workflows = tuple(workflow for workflow in workflows if workflow.assets)
    if not workflows:
        installed = ", ".join(sorted(providers))
        failed = _failed(
            workflow_path,
            "The file defines no ingestion workflow. Decorate a function with an "
            f"installed ingestion provider's decorator (installed: {installed}).",
        )
        return replace(failed, no_workflow=True)

    findings: list[WorkflowFinding] = []
    for workflow in workflows:
        findings.extend(_shared_findings(workflow))
        findings.extend(_provider_findings(providers[workflow.provider], workflow))
    return WorkflowCheck(path=workflow_path, workflows=workflows, findings=tuple(findings))


def cron_problems(expression: str) -> list[str]:
    """Return why a five-field cron expression is invalid; empty when valid.

    ``never`` is valid too: it keeps an asset out of the project's own schedule.
    """
    if expression == NO_SCHEDULE:
        return []
    parts = expression.split()
    if len(parts) != 5:
        return [
            f"Cron expression {expression!r} must have 5 fields "
            "(minute hour day-of-month month day-of-week)."
        ]
    return [
        f"Cron {label} field {value!r} is not valid."
        for value, (label, low, high, names) in zip(parts, _CRON_FIELDS, strict=True)
        if not _cron_field_valid(value, low, high, names)
    ]


def _shared_findings(workflow: IngestionWorkflow) -> list[WorkflowFinding]:
    """Checks that apply to every provider's assets."""
    findings: list[WorkflowFinding] = []
    for asset in workflow.assets:
        cron = asset.run.cron if asset.run is not None else None
        if cron:
            findings.extend(
                WorkflowFinding("error", problem, asset_key=asset.key)
                for problem in cron_problems(cron)
            )
    return findings


def _provider_findings(
    plugin: IngestionProviderPlugin, workflow: IngestionWorkflow
) -> list[WorkflowFinding]:
    """Run the provider's own workflow checks, reporting a crash as an error."""
    try:
        return list(plugin.check_workflow(workflow))
    except Exception as exc:
        return [
            WorkflowFinding(
                "error", f"{workflow.provider} could not check the workflow: {_describe(exc)}"
            )
        ]


def _ingestion_providers() -> dict[str, IngestionProviderPlugin]:
    """Return installed ingestion provider plugins by name."""
    import phlo.ingest
    from phlo.plugins.discovery.registry import get_global_registry

    registry = get_global_registry()
    providers: dict[str, IngestionProviderPlugin] = {}
    for name in phlo.ingest.providers():
        plugin = registry.get("ingestion_provider", name)
        if isinstance(plugin, IngestionProviderPlugin):
            providers[name] = plugin
    return providers


def _assets(plugin: IngestionProviderPlugin) -> list[Any]:
    return list(plugin.get_asset_retriever()())


def _asset_ids(plugin: IngestionProviderPlugin) -> set[int]:
    return {id(asset) for asset in _assets(plugin)}


def _import_workflow_module(path: Path) -> Any:
    """Import a workflow file under a private module name.

    The project root goes on ``sys.path`` only while the module executes so
    project-local imports (``workflows.schemas...``) resolve, and the private
    module name and the project modules it imported are dropped afterwards.
    """
    import_root = str(_project_import_root(path))
    module_name = f"_phlo_workflow_check_{next(_module_counter)}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} is not a Python module")
    module = importlib.util.module_from_spec(spec)
    inserted = import_root not in sys.path
    if inserted:
        sys.path.insert(0, import_root)
    # Project modules (``workflows.schemas...``) are imported afresh so an
    # edited schema is seen, and the process's own copies are put back after.
    cached = {
        name: sys.modules.pop(name)
        for name in [name for name in sys.modules if name.split(".")[0] == "workflows"]
    }
    _bind_project_workflows(Path(import_root))
    sys.modules[module_name] = module
    # Workflow and schema files are often written moments before they are
    # checked; drop the finders' cached directory listings so they are seen.
    importlib.invalidate_caches()
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(module_name, None)
        for name in [name for name in sys.modules if name.split(".")[0] == "workflows"]:
            sys.modules.pop(name, None)
        sys.modules.update(cached)
        if inserted:
            sys.path.remove(import_root)
    return module


def _bind_project_workflows(root: Path) -> None:
    """Bind ``workflows`` to this project's folder before the file imports from it.

    Without this, a ``workflows`` package elsewhere on ``sys.path`` (another
    project, or a regular package beating this project's namespace folder)
    could answer ``workflows.schemas...`` imports.
    """
    folder = root / "workflows"
    if not folder.is_dir():
        return
    init = folder / "__init__.py"
    if init.is_file():
        spec = importlib.util.spec_from_file_location(
            "workflows", init, submodule_search_locations=[str(folder)]
        )
    else:
        spec = importlib.machinery.ModuleSpec("workflows", None, is_package=True)
        spec.submodule_search_locations = [str(folder)]
    if spec is None:
        return
    package = importlib.util.module_from_spec(spec)
    sys.modules["workflows"] = package
    if spec.loader is not None:
        spec.loader.exec_module(package)


def _project_import_root(path: Path) -> Path:
    """Return the directory that holds ``workflows/`` for project-local imports."""
    parts = path.resolve().parts
    if "workflows" in parts[1:]:
        return Path(*parts[: parts.index("workflows", 1)])
    return Path.cwd().resolve()


def _cron_field_valid(value: str, low: int, high: int, names: dict[str, int]) -> bool:
    """Check one cron field: ``*``, ``?``, numbers, names, ranges, steps and lists."""
    if "," in value:
        return all(_cron_field_valid(item, low, high, names) for item in value.split(","))
    base, _, step = value.partition("/")
    if step and not (step.isdigit() and int(step) > 0):
        return False
    if base in {"*", "?"}:
        return True
    start, _, end = base.partition("-")
    numbers: list[int] = []
    for item in [start, end] if end else [start]:
        number = _cron_number(item, names)
        if number is None or not low <= number <= high:
            return False
        numbers.append(number)
    return numbers == sorted(numbers)


def _cron_number(value: str, names: dict[str, int]) -> int | None:
    """A cron field value as a number: digits or a three-letter month/day name."""
    if value.isdigit():
        return int(value)
    return names.get(value.upper())


def _failed(path: Path, message: str) -> WorkflowCheck:
    return WorkflowCheck(path=path, workflows=(), findings=(WorkflowFinding("error", message),))


def _describe(exc: BaseException) -> str:
    text = str(exc).strip()
    name = type(exc).__name__
    if not text:
        return name
    return text if text.startswith(name) else f"{name}: {text}"


def findings_text(findings: Iterable[WorkflowFinding]) -> list[str]:
    """Render findings as one line each."""
    return [finding.text() for finding in findings]


__all__ = [
    "WorkflowCheck",
    "WorkflowValidationError",
    "check_workflow_file",
    "cron_problems",
    "findings_text",
    "validate_workflow_file",
]
