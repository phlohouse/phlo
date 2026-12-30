"""Build the project's reports, and find what was built.

Each report is an export: a build writes ``report.html`` into a folder of its own
under ``.phlo/reports/<name>/`` and then becomes the current one, inside a
write-audit-publish run only once that run is published. Without a ``cron`` a
report is built again when it was changed, or when one of its tables was loaded.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.load_history import NewestLoads
from phlo.capabilities.registry import assets_read_through, get_capability_registry
from phlo.capabilities.report_renderers import ReportInvalid, ReportOutline, ReportRenderer
from phlo.capabilities.runtime import routing_from_context
from phlo.capabilities.specs import DOMAIN_FOLDER_METADATA, WatchSpec
from phlo.exceptions import PhloConfigError
from phlo.exports import ExportContext, export, waits_for_run, was_released
from phlo.logging import get_logger
from phlo.project_files import digest
from phlo.project_layout import SHARED, folder_of
from phlo.reports.access import Person, builds_as, content_digest, person_now, read_save
from phlo.reports.files import (
    ReportFile,
    ReportRefused,
    ReportSettings,
    read_report,
    report_files,
)
from phlo.reports.queries import AllowTables, queries_for
from phlo.security.reader import reading_as

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

logger = get_logger(__name__)

BUILDS = Path(".phlo") / "reports"
PAGE = "report.html"
PRINT = "report.pdf"
GROUP = "reports"
#: How many builds of a report are kept, the current one among them.
KEPT = 50
_LOOK_EVERY = 30
# A run loads its tables one after the other, and a report reads several.
_SETTLED_AFTER = 20.0


def asset_name(report: str) -> str:
    """What the asset that builds a report is called."""
    return f"report_{report}"


def installed_renderer() -> ReportRenderer | None:
    """The report renderer that is installed, or None without one."""
    specs = get_capability_registry().list("report_renderer")
    if len(specs) > 1:
        names = ", ".join(sorted(spec.name for spec in specs))
        raise PhloConfigError(message=f"Install one report renderer, and not several: {names}")
    return specs[0].provider if specs else None


def renderer() -> ReportRenderer:
    """The installed report renderer."""
    found = installed_renderer()
    if found is None:
        raise PhloConfigError(
            message="Nothing that draws reports is installed",
            suggestions=["Run `phlo packages install phlo-reports`"],
        )
    return found


def outline_of(root: Path, file: ReportFile) -> ReportOutline:
    """What a report says about itself. Raises ReportInvalid when it cannot be read."""
    return renderer().outline(file.path, file.text, root=file.path.parent)


def register_report_assets(root: Path) -> None:
    """Register one asset for each report, once something draws them.

    A report with a mistake in it still gets its asset, whose run says what is wrong.
    One report must not keep the rest of the project from loading.
    """
    reports = report_files(root)
    if not reports or installed_renderer() is None:
        return
    assets = {spec.key: spec for spec in get_capability_registry().list("asset")}
    known: dict[str, Path] = {}
    for file in reports:
        name = file.stem
        if (other := known.setdefault(name, file)) is not file:
            raise PhloConfigError(
                message=f"{file.relative_to(root)}: {other.relative_to(root)} has the same name",
                suggestions=["Give one of the two reports another name"],
            )
        existing = assets.get(asset_name(name))
        if existing is not None and existing.metadata.get("phlo/report") != name:
            raise PhloConfigError(
                message=f"{file.relative_to(root)}: the project already has an asset called "
                f"{asset_name(name)}",
                suggestions=["Give the report's file another name"],
            )
        _register(root, name, file)


def _register(root: Path, name: str, path: Path) -> None:
    settings, title, tables = ReportSettings(), name, set[str]()
    try:
        file = read_report(root, name)
        settings = file.settings
        outline = outline_of(root, file)
        title = outline.title
        tables = tables_of(root, outline)
    except (ReportRefused, ValueError) as exc:
        logger.warning("report_unreadable", report=name, error=str(exc))
    outputs = {"report": PAGE, **({"print": PRINT} if settings.pdf else {})}

    def write(context: ExportContext) -> None:
        build(root, name, context)

    write.__doc__ = title
    export(
        name=asset_name(name),
        destination=root / BUILDS,
        outputs=outputs,
        reads=sorted(tables),
        group=GROUP,
        deliver_to=settings.deliver_to,
        cron=settings.cron,
        watch=None
        if settings.cron
        else WatchSpec(fn=lambda: pending(root, name), interval_seconds=_LOOK_EVERY),
        metadata={
            "phlo/report": name,
            DOMAIN_FOLDER_METADATA: folder_of(path.relative_to(root)) or SHARED,
        },
    )(write)


def tables_of(root: Path, outline: ReportOutline) -> set[str]:
    """The tables that a report reads, without running anything. What cannot be told is left out."""
    from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable
    from phlo.config.project import get_default_environment_ref
    from phlo.reports.queries import tables_named

    env, ref = get_default_environment_ref(root)
    try:
        queries = queries_for(root, env=env, ref=ref, allow=lambda _: None)
    except ReadOnlyQueryUnavailable:
        return set()
    found: set[str] = set()
    for sql in outline.queries.values():
        try:
            found |= tables_named(queries, sql, outline.parameters)
        except ValueError:
            continue  # The build says what is wrong with it.
    return found


def build(root: Path, name: str, context: ExportContext) -> None:
    """Write one build of a report into ``context``'s folder."""
    from phlo.config.project import get_default_environment_ref

    routing = routing_from_context(context.runtime)
    file = read_report(root, name)
    outline = outline_of(root, file)
    person = builds_as(read_save(root, name), file, outline)
    # Before the queries, so that a table loaded while they run counts as new.
    state = state_of(root, file, outline)
    env, ref = get_default_environment_ref(root)
    queries = queries_for(
        root, env=env, ref=routing.ref or ref, allow=_allowed_to(root, person, env)
    )
    drawer = renderer()
    with reading_as(person_now(root, person)[0] if person is not None else None):
        page = drawer.render(
            file.path,
            file.text,
            root=file.path.parent,
            values={},
            run=queries.run,
            sources=queries.sources,
        )
    (context.staging_dir / PAGE).write_text(page.html, encoding="utf-8")
    if file.settings.pdf:
        (context.staging_dir / PRINT).write_bytes(drawer.pdf(page.html))
    for warning in page.warnings:
        context.runtime.logger.warning(f"{name}: {warning}")
    context.details.update(
        title=outline.title,
        built_as=person.subject if person is not None else None,
        built_at=datetime.now(UTC).isoformat(),
        content=content_digest(file, outline),
        state=state,
        tables=sorted(queries.tables),
        warnings=list(page.warnings),
        waited_for=waits_for_run(context.runtime),
    )
    prune(root, name)


def _allowed_to(root: Path, person: Person | None, env: str) -> AllowTables:
    """Refuses what whoever the report is built for may no longer query."""
    if person is None:
        # As an export: the project's files name the tables, and every policy applies.
        return lambda _: None
    from phlo.capabilities.interfaces import DecisionContext
    from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable
    from phlo.capabilities.resolver import resolve_capability
    from phlo.config.project import get_configured_authorization_backend_name
    from phlo.rbac.models import CanonicalAction
    from phlo.security.table_rules import allows_on_table

    found = resolve_capability(
        "authorization_policy_backend", get_configured_authorization_backend_name(root)
    )
    if found is None:
        raise ReadOnlyQueryUnavailable("Nothing here can tell what the report's author may read.")
    backend = found.provider
    _, principal = person_now(root, person)

    def allow(tables: Iterable[str]) -> None:
        refused = [
            table
            for table in sorted(tables)
            if not allows_on_table(
                backend,
                principal,
                CanonicalAction.TABLE_QUERY.value,
                DecisionContext(environment=env),
                env=env,
                table=table,
            )
        ]
        if refused:
            raise ReportInvalid(
                f"{person.subject}, who saved this report last, may not query "
                f"{', '.join(refused)}. Somebody who may has to save it."
            )

    return allow


def pending(root: Path, name: str) -> str | None:
    """Names what is newer than the last build, or None when that is nothing."""
    try:
        file = read_report(root, name)
        outline = outline_of(root, file)
    except (ReportRefused, ValueError) as exc:
        # Built once as it is, so that its run says what is wrong.
        return digest(str(exc))
    newest = max(_loads(tables_of(root, outline)).values(), default=None)
    if newest is not None and time.time() - newest.timestamp() < _SETTLED_AFTER:
        return None
    state = state_of(root, file, outline)
    current = current_build(root, name)
    return None if current is not None and current.state == state else state


def state_of(root: Path, file: ReportFile, outline: ReportOutline) -> str:
    """Names the report as it is, with the loads of its tables that readers can see."""
    save = read_save(root, file.name)
    tables = tables_of(root, outline)
    loads = {key: loaded.isoformat() for key, loaded in _loads(tables).items()}
    unknown = [table for table in tables if not assets_read_through(table)]
    return digest(
        json.dumps(
            [
                content_digest(file, outline),
                # Saving a report again also makes it the work of whoever saved it.
                builds_as(save, file, outline) is not None and save is not None and save.saved_at,
                sorted(loads.items()),
                # Nobody says when these change, so a new day has to do.
                datetime.now(UTC).date().isoformat() if unknown else None,
            ]
        )
    )


_history: tuple[float, dict[str, datetime]] = (0.0, {})


def _loads(tables: Iterable[str]) -> dict[str, datetime]:
    """When each asset that writes ``tables`` last wrote something that readers can see."""
    keys = {key for table in tables for key in assets_read_through(table)}
    newest = _newest_loads(keys) if keys else {}
    return {key: newest[key] for key in sorted(keys) if key in newest}


def _newest_loads(assets: Collection[str]) -> dict[str, datetime]:
    """The newest load of at least these assets. A list of all is kept for a moment."""
    global _history
    from phlo.operations.run_history import load_history_of
    from phlo.orchestrators.selection import get_active_orchestrator

    adapter = get_active_orchestrator()
    if isinstance(adapter, NewestLoads):
        return adapter.newest_loads(assets)
    read, found = _history
    if time.monotonic() - read < _LOOK_EVERY / 2 and read:
        return found
    found = {}
    try:
        for load in load_history_of()[1].list_loads():
            found[load.asset] = max(load.loaded_at, found.get(load.asset, load.loaded_at))
    except PhloConfigError as exc:
        # Nothing ran yet, or this orchestrator keeps no such history.
        logger.debug("report_loads_unknown", error=str(exc))
    _history = (time.monotonic(), found)
    return found


@dataclass(frozen=True, slots=True)
class Build:
    """One build of a report."""

    # Names it among the report's builds.
    key: str
    folder: Path
    run_id: str
    title: str
    built_at: str
    built_as: str | None
    content: str
    state: str
    tables: tuple[str, ...]
    warnings: tuple[str, ...]
    # The write-audit-publish run whose data it was made from, which may be refused.
    waited_for: str | None
    current: bool = False

    @property
    def page(self) -> Path:
        return self.folder / PAGE

    @property
    def printed(self) -> Path | None:
        path = self.folder / PRINT
        return path if path.is_file() else None


def builds(root: Path, name: str) -> list[Build]:
    """The builds of a report that were published, newest first."""
    return [
        one
        for one in _all_builds(root, name)
        if one.current
        or one.waited_for is None
        or was_released(one.waited_for, asset_name(name), root)
    ]


def _all_builds(root: Path, name: str) -> list[Build]:
    folder = root / BUILDS / asset_name(name)
    current = _current_folder(folder)
    runs = folder / "runs"
    found = [_read_build(one) for one in runs.iterdir()] if runs.is_dir() else []
    return [
        replace(one, current=current is not None and one.key == current.name)
        for one in sorted(filter(None, found), key=lambda one: one.built_at, reverse=True)
    ]


def current_build(root: Path, name: str) -> Build | None:
    """The build that people see, or None before the first."""
    folder = _current_folder(root / BUILDS / asset_name(name))
    found = _read_build(folder) if folder is not None else None
    return replace(found, current=True) if found is not None else None


def prune(root: Path, name: str) -> None:
    """Remove the oldest builds, so that there is room for one more."""
    for old in _all_builds(root, name)[KEPT - 1 :]:
        if not old.current:
            shutil.rmtree(old.folder, ignore_errors=True)


def forget_builds(root: Path, name: str) -> None:
    """Remove every build of a report that is gone."""
    shutil.rmtree(root / BUILDS / asset_name(name), ignore_errors=True)


def _current_folder(folder: Path) -> Path | None:
    try:
        pointer = json.loads((folder / "current.json").read_text(encoding="utf-8"))
        return (folder / str(pointer["manifest"])).parent
    except (OSError, ValueError, KeyError):
        return None


def _read_build(folder: Path) -> Build | None:
    try:
        metadata: dict[str, Any] = json.loads(
            (folder / "manifest.json").read_text(encoding="utf-8")
        )["metadata"]
        details = metadata["details"]
        return Build(
            key=folder.name,
            folder=folder,
            run_id=str(metadata["run_id"]),
            title=str(details["title"]),
            built_at=str(details["built_at"]),
            built_as=details["built_as"],
            content=str(details["content"]),
            state=str(details["state"]),
            tables=tuple(details["tables"]),
            warnings=tuple(details["warnings"]),
            waited_for=details["waited_for"],
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None


def may_see_build(build: Build, *, saved_as_it_is: bool, manage: bool) -> bool:
    """Whether the readers in the report's file may open this build.

    Somebody who can change that file, but not the report, could add themselves. So
    while the file is not what its author saved, its readers get only builds that
    used nobody's access.
    """
    return manage or saved_as_it_is or build.built_as is None
