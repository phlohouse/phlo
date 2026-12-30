"""Provider-neutral validation of ingestion pipeline files.

One shared check works for every installed ingestion provider: the pipeline
file is imported in isolation, and the assets it registers with each
provider's asset retriever show which providers it uses. Each of those
providers then checks its own assets through
:meth:`IngestionProviderPlugin.check_pipeline`, so an ingestion package
declares how its pipelines are validated and core never names one.

Imported by phlo.cli.commands.pipeline (``phlo pipeline check``) and the
authoring API (``POST /api/v1/authoring/pipelines/validate``).
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import itertools
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.specs import NO_SCHEDULE
from phlo.plugins.base.ingestion_provider import (
    IngestionPipeline,
    IngestionProviderPlugin,
    PipelineFinding,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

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


class PipelineValidationError(ValueError):
    """Raised when a pipeline file has errors; ``check`` holds every finding."""

    def __init__(self, check: PipelineCheck) -> None:
        self.check = check
        errors = "; ".join(finding.text() for finding in check.errors)
        super().__init__(f"Pipeline validation failed for {check.path}: {errors}")


@dataclass(frozen=True)
class PipelineCheck:
    """The outcome of checking one pipeline file."""

    path: Path
    pipelines: tuple[IngestionPipeline, ...]
    findings: tuple[PipelineFinding, ...]
    # The file is fine Python and loads nothing, such as one with schemas.
    no_pipeline: bool = False

    @property
    def errors(self) -> tuple[PipelineFinding, ...]:
        """Findings that make the pipeline invalid."""
        return tuple(finding for finding in self.findings if finding.severity == "error")

    @property
    def warnings(self) -> tuple[PipelineFinding, ...]:
        """Findings worth reviewing that do not block the pipeline."""
        return tuple(finding for finding in self.findings if finding.severity == "warning")

    @property
    def valid(self) -> bool:
        """Whether the pipeline has no errors."""
        return not self.errors

    @property
    def providers(self) -> tuple[str, ...]:
        """Ingestion providers the pipeline file uses."""
        return tuple(pipeline.provider for pipeline in self.pipelines)

    @property
    def asset_keys(self) -> tuple[str, ...]:
        """Asset keys the pipeline file defines."""
        return tuple(asset.key for pipeline in self.pipelines for asset in pipeline.assets)


def validate_pipeline_file(path: Path | str) -> PipelineCheck:
    """Check a pipeline file and raise :class:`PipelineValidationError` on errors."""
    check = check_pipeline_file(path)
    if not check.valid:
        raise PipelineValidationError(check)
    return check


def check_pipeline_file(path: Path | str) -> PipelineCheck:
    """Check one ingestion pipeline file with every provider it uses.

    Never raises for problems in the file itself: they are returned as
    findings. A file is invalid when it cannot be imported, defines no
    ingestion asset with an installed provider, or a provider reports an error.
    """
    pipeline_path = Path(path)
    if not pipeline_path.is_file():
        return _failed(pipeline_path, "File does not exist.")

    providers = _ingestion_providers()
    if not providers:
        return _failed(
            pipeline_path,
            "No ingestion package is installed, so no pipeline can be defined. "
            "Install an ingestion package.",
        )

    before = {name: _asset_ids(plugin) for name, plugin in providers.items()}
    try:
        module = _import_pipeline_module(pipeline_path)
    except Exception as exc:
        return _failed(pipeline_path, f"Could not import the pipeline: {_describe(exc)}")

    pipelines = tuple(
        IngestionPipeline(
            path=pipeline_path,
            provider=name,
            module=module,
            assets=tuple(
                asset for asset in _assets(plugin) if id(asset) not in before.get(name, set())
            ),
        )
        for name, plugin in sorted(providers.items())
    )
    pipelines = tuple(pipeline for pipeline in pipelines if pipeline.assets)
    if not pipelines:
        installed = ", ".join(sorted(providers))
        failed = _failed(
            pipeline_path,
            "The file defines no ingestion pipeline. Decorate a function with an "
            f"installed ingestion provider's decorator (installed: {installed}).",
        )
        return replace(failed, no_pipeline=True)

    findings: list[PipelineFinding] = []
    for pipeline in pipelines:
        findings.extend(_shared_findings(pipeline))
        findings.extend(_provider_findings(providers[pipeline.provider], pipeline))
    return PipelineCheck(path=pipeline_path, pipelines=pipelines, findings=tuple(findings))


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


def _shared_findings(pipeline: IngestionPipeline) -> list[PipelineFinding]:
    """Checks that apply to every provider's assets."""
    findings: list[PipelineFinding] = []
    for asset in pipeline.assets:
        cron = asset.run.cron if asset.run is not None else None
        if cron:
            findings.extend(
                PipelineFinding("error", problem, asset_key=asset.key)
                for problem in cron_problems(cron)
            )
    return findings


def _provider_findings(
    plugin: IngestionProviderPlugin, pipeline: IngestionPipeline
) -> list[PipelineFinding]:
    """Run the provider's own pipeline checks, reporting a crash as an error."""
    try:
        return list(plugin.check_pipeline(pipeline))
    except Exception as exc:
        return [
            PipelineFinding(
                "error", f"{pipeline.provider} could not check the pipeline: {_describe(exc)}"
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


def _import_pipeline_module(path: Path) -> Any:
    """Import a pipeline file under a private module name.

    The project root goes on ``sys.path`` only while the module executes so
    project-local imports (``domains.shop.schemas``) resolve, and the private
    module name and the project modules it imported are dropped afterwards.
    """
    import_root = str(_project_import_root(path))
    module_name = f"_phlo_pipeline_check_{next(_module_counter)}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} is not a Python module")
    module = importlib.util.module_from_spec(spec)
    inserted = import_root not in sys.path
    if inserted:
        sys.path.insert(0, import_root)
    # Project modules (``domains.shop.schemas``) are imported afresh so an
    # edited schema is seen, and the process's own copies are put back after.
    cached = {
        name: sys.modules.pop(name)
        for name in [name for name in sys.modules if name.split(".")[0] == "domains"]
    }
    _bind_project_pipelines(Path(import_root))
    sys.modules[module_name] = module
    # Pipeline and schema files are often written moments before they are
    # checked; drop the finders' cached directory listings so they are seen.
    importlib.invalidate_caches()
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(module_name, None)
        for name in [name for name in sys.modules if name.split(".")[0] == "domains"]:
            sys.modules.pop(name, None)
        sys.modules.update(cached)
        if inserted:
            sys.path.remove(import_root)
    return module


def _bind_project_pipelines(root: Path) -> None:
    """Bind ``domains`` to this project's folder before the file imports from it.

    Without this, a ``domains`` package elsewhere on ``sys.path`` (another
    project, or a regular package beating this project's namespace folder)
    could answer ``domains.shop.schemas`` imports.
    """
    folder = root / "domains"
    if not folder.is_dir():
        return
    init = folder / "__init__.py"
    if init.is_file():
        spec = importlib.util.spec_from_file_location(
            "domains", init, submodule_search_locations=[str(folder)]
        )
    else:
        spec = importlib.machinery.ModuleSpec("domains", None, is_package=True)
        spec.submodule_search_locations = [str(folder)]
    if spec is None:
        return
    package = importlib.util.module_from_spec(spec)
    sys.modules["domains"] = package
    if spec.loader is not None:
        spec.loader.exec_module(package)


def _project_import_root(path: Path) -> Path:
    """Return the directory that holds ``domains/`` for project-local imports."""
    parts = path.resolve().parts
    if "domains" in parts[1:]:
        return Path(*parts[: parts.index("domains", 1)])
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


def _failed(path: Path, message: str) -> PipelineCheck:
    return PipelineCheck(path=path, pipelines=(), findings=(PipelineFinding("error", message),))


def _describe(exc: BaseException) -> str:
    text = str(exc).strip()
    name = type(exc).__name__
    if not text:
        return name
    return text if text.startswith(name) else f"{name}: {text}"


def findings_text(findings: Iterable[PipelineFinding]) -> list[str]:
    """Render findings as one line each."""
    return [finding.text() for finding in findings]


__all__ = [
    "PipelineCheck",
    "PipelineValidationError",
    "check_pipeline_file",
    "cron_problems",
    "findings_text",
    "validate_pipeline_file",
]
