"""``phlo dbt adopt`` and ``phlo dbt portability``.

``adopt`` moves an existing dbt project (written for Snowflake, BigQuery,
Databricks or another warehouse) into the lakehouse; ``portability`` checks a
dbt project's SQL against any engine's dialect. Both take the target dialect
from the engine phlo runs dbt on, so they work for every query engine plugin
without naming one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click
from phlo.cli import show
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.output import json_envelope, user_error
from phlo.config.process import get_process_settings
from phlo.operations.stack_checks import lake_columns
from phlo.sql_portability import (
    PortabilityIssue,
    check_paths,
    depends_on_types,
    describe,
    display_name,
    validate_dialect,
)

from phlo_dbt.adopt import (
    AdoptError,
    AdoptReport,
    adopt_project,
    detect_source_dialect,
    model_settings,
    project_hook_issues,
    read_project_config,
    sql_paths,
)
from phlo_dbt.authorization import get_dbt_adapter
from phlo_dbt.discovery import DEFAULT_DBT_PROJECT_DIR, find_dbt_projects


def _project_root() -> Path:
    root = Path(get_process_settings().get("PHLO_PROJECT_PATH", Path.cwd())).resolve()
    if not (root / "phlo.yaml").is_file():
        raise click.ClickException(
            f"{root} is not a phlo project (no phlo.yaml); run this from the project folder"
        )
    return root


def lakehouse_dialect() -> str:
    """The SQL dialect of the engine phlo runs dbt on.

    An engine may declare ``sql_dialect`` in its query-engine metadata; the
    engine's own name is the dialect otherwise.
    """
    from phlo.application.discovery import discover_resources
    from phlo.capabilities import resolve_capability

    from phlo_dbt.runtime_config import resolve_dbt_runtime_config

    # Only the engine counts, also while a model of this project does not parse.
    discover_resources()
    engine = resolve_dbt_runtime_config().engine_type
    resolution = resolve_capability("query_engine", engine)
    declared = (getattr(resolution, "metadata", None) or {}).get("sql_dialect")
    name = declared if isinstance(declared, str) and declared else engine
    try:
        return validate_dialect(name)
    except ValueError as exc:
        raise click.ClickException(
            f"phlo runs dbt on {engine!r}, whose SQL dialect phlo cannot read; pass --to"
        ) from exc


def known_functions(dialect: str) -> frozenset[str]:
    """Function names an installed query engine with ``dialect`` says it has.

    Engines may offer ``sql_function_names()``; the check then does not report
    a function the engine has under the name written, even when sqlglot writes
    it another way. Without one, nothing is assumed.
    """
    from phlo.application.discovery import discover_resources
    from phlo.capabilities.registry import get_capability_registry

    try:
        discover_resources()
        specs = get_capability_registry().list("query_engine")
    except Exception:  # reason: no engine installed means no extra names
        return frozenset()
    names: set[str] = set()
    for spec in specs:
        declared = (getattr(spec, "metadata", None) or {}).get("sql_dialect") or spec.name
        lister = getattr(spec.provider, "sql_function_names", None)
        if str(declared).lower() != dialect or not callable(lister):
            continue
        try:
            names.update(str(name).upper() for name in lister())
        except Exception:  # reason: a failing list only means fewer known names
            continue
    return frozenset(names)


def _model_schemas(project_name: str, destination: Path, *, others: bool) -> list[str]:
    """Every schema phlo may build the adopted project's models in.

    DBT_QUERY_SCHEMA, or ``<project>_<schema>`` when DBT_PROJECT_DIRS runs it
    next to other projects without a shared schema (as resolve_dbt_runtime_config
    does). When other projects exist but federation is not configured yet,
    both are possible, so both are checked.
    """
    from phlo_dbt.settings import get_settings

    settings = get_settings()
    plain = settings.dbt_query_schema
    prefixed = f"{project_name}_{plain}"
    if settings.dbt_shared_schema:
        return [plain]
    activated = [path.resolve() for path in settings.dbt_project_paths]
    if len(activated) > 1 and destination.resolve() in activated:
        return [prefixed]
    return [plain, prefixed] if others or len(activated) > 1 else [plain]


def _dialect_option(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return validate_dialect(value)
    except ValueError as exc:
        raise click.BadParameter(str(exc)) from exc


def _print_issues(issues: list[PortabilityIssue], write: str) -> None:
    for issue in issues:
        show.line(f"  {issue.source}: statement {issue.statement}: {issue.reason}")
        if issue.target_reading:
            show.line(f"      {display_name(write)} form: {issue.target_reading}")


def _print_report(report: AdoptReport, root: Path) -> None:
    try:
        where = report.destination.relative_to(root).as_posix()
    except ValueError:
        where = str(report.destination)
    if report.edits:
        show.heading("Changed")
        for edit in report.edits:
            show.line(f"  {edit}")
        show.line()
    if report.ported:
        show.heading(f"Rewritten for {display_name(report.write)}")
        for path in report.ported:
            show.line(f"  {path}")
        show.line()
    if report.hand_port:
        count = show.count(len(report.hand_port), "statement")
        show.heading(f"{count} to rewrite by hand")
        _print_issues(report.hand_port, report.write)
        show.line()
    if report.sources:
        show.heading("Source tables that the models read")
        for table in report.sources:
            show.line(f"  {table}")
        show.note(
            "Load each into the lakehouse under the same schema, for example with Sling or dlt. "
            "The models run after the load."
        )
        show.line()
    said = "Nothing has changed yet. This would adopt" if report.dry_run else "Adopted"
    show.done(
        f"{said} {report.source}",
        [
            ("Folder", where),
            (
                "SQL",
                f"written for {display_name(report.read)}, run on {display_name(report.write)}",
            ),
            ("Files", f"{report.files} copied, without target/, dbt_packages/, logs/ and profiles"),
            ("As they are", show.count(report.portable, "SQL file")),
            ("Notes", "\n".join(report.notes)),
        ],
        next=[
            ("phlo dbt compile", "see that dbt reads the project"),
            ("phlo dbt portability --compiled", "check the SQL that dbt makes"),
            ("phlo run", "build the models"),
        ],
    )


def _will_run(destination: Path, root: Path) -> bool:
    """Whether phlo's dbt settings pick up a project at ``destination`` once it exists.

    Called only when no other dbt project is under domains/: the configured
    project directories, the default folder, or discovery under domains/.
    """
    from phlo_dbt.settings import get_settings

    settings = get_settings()
    target = destination.resolve()
    configured = [path.strip() for path in settings.dbt_project_dirs.split(",") if path.strip()]
    if configured:
        return any((root / path).resolve() == target for path in configured)
    configured_dir = (root / settings.dbt_project_dir).resolve()
    if target == configured_dir:
        return True
    if settings.dbt_project_dir != DEFAULT_DBT_PROJECT_DIR.as_posix() or configured_dir.exists():
        return False
    return (root / "domains").resolve() in target.parents


def _shown_path(path: Path, root: Path) -> str:
    """Show a path relative to the lakehouse root when it is inside it, else absolute."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


@click.command("adopt")
@click.argument("source", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option(
    "--from",
    "read",
    default=None,
    help="SQL dialect the project was written for (default: its dbt profile's adapter).",
)
@click.option(
    "--to", "write", default=None, help="SQL dialect to port to (default: the lakehouse's)."
)
@click.option(
    "--into",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help=f"Where to put the project (default: {DEFAULT_DBT_PROJECT_DIR}).",
)
@click.option(
    "--source-schema",
    default=None,
    help="Point every dbt source at this lakehouse schema (default: keep each source's schema).",
)
@click.option("--no-port", is_flag=True, help="Check the SQL but do not rewrite it.")
@click.option("--dry-run", is_flag=True, help="Show what would change without writing anything.")
@click.option("--json", "output_json", is_flag=True, help="Print the report as JSON.")
def adopt_cmd(
    source: Path,
    read: str | None,
    write: str | None,
    into: Path | None,
    source_schema: str | None,
    no_port: bool,
    dry_run: bool,
    output_json: bool,
) -> None:
    """Move an existing dbt project into this lakehouse and port its SQL."""
    root = _project_root()
    if not dry_run:
        enforce_surface_mutation_authorization("dbt.adopt", get_dbt_adapter)
    try:
        config = read_project_config(source.resolve())
    except AdoptError as exc:
        raise click.ClickException(str(exc)) from exc
    detected = detect_source_dialect(source.resolve(), config)
    read = _dialect_option(read)
    if read is None:
        if detected is None:
            raise click.ClickException(
                "Cannot tell which warehouse the project was written for: no profiles.yml "
                f"names profile {config.get('profile')!r}. Pass --from (for example "
                "--from snowflake)."
            )
        read = _dialect_option(detected.adapter)
    write = _dialect_option(write) or lakehouse_dialect()
    destination = into if into is not None else DEFAULT_DBT_PROJECT_DIR
    if not destination.is_absolute():
        destination = root / destination
    others = [
        path for path in find_dbt_projects(root_dir=root) if path.resolve() != destination.resolve()
    ]
    try:
        report = adopt_project(
            source,
            destination,
            read=read or write,
            write=write,
            source_schema=source_schema,
            port=not no_port,
            dry_run=dry_run,
            model_schema=_model_schemas(
                str(config.get("name") or source.resolve().name),
                destination,
                others=bool(others),
            ),
            known_functions=known_functions(write),
            profile_schema=detected.schema if detected else None,
        )
    except AdoptError as exc:
        raise click.ClickException(str(exc)) from exc
    if others:
        listed = ",".join(_shown_path(path, root) for path in [*others, destination])
        report.notes.append(
            "This lakehouse has another dbt project; phlo runs only the first it finds "
            f"unless DBT_PROJECT_DIRS={listed} is set."
        )
    elif not _will_run(destination, root):
        report.notes.append(
            "phlo will not find a dbt project there on its own; set "
            f"DBT_PROJECT_DIR={_shown_path(destination, root)} (in phlo.yaml env: or the "
            "environment), or adopt into dbt."
        )
    if output_json:
        show.raw(json_envelope(data=report.to_dict()))
        return
    _print_report(report, root)


def _compiled_databases(project: Path) -> set[str]:
    """The databases that dbt writes for ``ref()`` where the project chooses none."""
    try:
        manifest = json.loads((project / "target" / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {
        node["database"]
        for node in manifest.get("nodes", {}).values()
        if node.get("database") and not node.get("config", {}).get("database")
    }


@click.command("portability")
@click.argument("paths", nargs=-1, type=click.Path(exists=True, path_type=Path))
@click.option(
    "--from",
    "read",
    default=None,
    help="Dialect the SQL is written in (default: the lakehouse's).",
)
@click.option(
    "--to",
    "targets",
    multiple=True,
    help="Dialect to check against; repeat for several engines (default: the lakehouse's).",
)
@click.option(
    "--compiled",
    is_flag=True,
    help="Check dbt's compiled SQL (target/compiled, after phlo dbt compile) instead of the source.",
)
@click.option("--json", "output_json", is_flag=True, help="Print the issues as JSON.")
def portability_cmd(
    paths: tuple[Path, ...],
    read: str | None,
    targets: tuple[str, ...],
    compiled: bool,
    output_json: bool,
) -> None:
    """Check that dbt SQL runs unchanged on the lakehouse engine (or the --to engines)."""
    from phlo_dbt.settings import get_settings

    lakehouse = None

    def default() -> str:
        nonlocal lakehouse
        if lakehouse is None:
            lakehouse = lakehouse_dialect()
        return lakehouse

    read_dialect = _dialect_option(read) or default()
    writes = [_dialect_option(target) or "" for target in targets] or [default()]
    selected = list(paths)
    inherited: dict[Path, dict[str, Any]] = {}
    hooks_of: tuple[Path, dict[str, Any]] | None = None
    catalogs = _compiled_databases(get_settings().dbt_project_path) if compiled else set()
    if not selected:
        project = get_settings().dbt_project_path
        if compiled:
            selected = [project / "target" / "compiled"]
            if not selected[0].exists():
                raise user_error(
                    f"{selected[0]} does not exist; compile the dbt project first.",
                    run="phlo dbt compile",
                    reason_code="compiled_sql_missing",
                )
        else:
            try:
                project_config = read_project_config(project)
            except AdoptError as exc:
                raise click.ClickException(str(exc)) from exc
            selected = sql_paths(project, project_config)
            inherited = model_settings(project, project_config)
            hooks_of = (project, project_config)
    results: dict[str, Any] = {}
    failed = 0
    checked = 0
    typed = any(depends_on_types(read_dialect, write) for write in writes)
    columns = lake_columns(read_dialect) if typed else {}
    for write in writes:
        checked, issues = check_paths(
            selected,
            read=read_dialect,
            write=write,
            known=known_functions(write),
            inherited=inherited,
            catalogs=catalogs,
            columns=columns,
        )
        if hooks_of is not None:
            issues.extend(project_hook_issues(*hooks_of, read=read_dialect, write=write))
        failed += len(issues)
        results[write] = issues
    if output_json:
        show.raw(
            json_envelope(
                data={
                    "from": read_dialect,
                    "files": checked,
                    "issues": {
                        write: [describe(issue) for issue in issues]
                        for write, issues in results.items()
                    },
                },
                status="error" if failed else "success",
            )
        )
        if failed:
            raise SystemExit(1)
        return
    for write, issues in results.items():
        change = show.count(len(issues), "statement") + " to change" if issues else "all of it runs"
        show.line(display_name(write), symbol="✗" if issues else "✓", aside=change)
        _print_issues(issues, write)
    if failed:
        raise click.ClickException(
            f"{show.count(failed, 'statement')} in {show.count(checked, 'file')} "
            "would not run as it is."
        )
