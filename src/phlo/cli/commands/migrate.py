"""Data migration CLI commands.

Subcommands validate and run migration specs (with dry-run override and
recorded execution history), list specs, report status, and run the dated
codemod that rewrites flow decorators.

Wired into the phlo CLI command tree by src/phlo/cli/main.py; runs migrations
through phlo.migrations.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from difflib import unified_diff
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.output import echo_json, json_option, user_error
from phlo.codemods.decorators_2026_05 import migrate_decorators_2026_05_source
from phlo.migrations.executor import (
    MigrationExecutor,
    read_migration_history,
)
from phlo.migrations.parser import MigrationSpecError, load_migration_spec

if TYPE_CHECKING:
    from phlo.codemods import domains as codemod_domains
    from phlo.config.migrations import ConfigMigration


_CODEMOD_SKIP_DIRS = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
}


@click.group("migrate")
def migrate_group() -> None:
    """Data migration commands."""


@migrate_group.command("decorators-2026-05")
@click.argument("path", type=click.Path(path_type=Path, exists=True))
@click.option("--check", is_flag=True, help="Fail if decorators 2026-05 migrations are needed.")
@click.option("--write", is_flag=True, help="Rewrite files in place.")
@click.option("--diff", "show_diff", is_flag=True, help="Print unified diffs for pending changes.")
@json_option
@require_mutation_authorization(
    "migrate.decorators_2026_05",
    when=lambda params: bool(params.get("write")),
)
def decorators_2026_05(
    path: Path, check: bool, write: bool, show_diff: bool, output_json: bool
) -> None:
    """Migrate May 2026 decorator APIs.

    Without --write this only reports pending changes. --check exits with
    status 1 when any file still needs migration, so it can gate CI.
    """
    if check and write:
        raise click.UsageError("Use either --check or --write, not both.")

    changed = _migrated_files(path)
    if write:
        # Once all of them are read: a bad file leaves none half migrated.
        for file_path, _, code in changed:
            file_path.write_bytes(code.encode("utf-8"))

    if output_json:
        echo_json(
            {
                "needed": len(changed),
                "written": bool(write),
                "files": [
                    {
                        "path": str(file_path),
                        **(
                            {
                                "diff": "".join(
                                    unified_diff(
                                        before.splitlines(keepends=True),
                                        after.splitlines(keepends=True),
                                        fromfile=f"{file_path} (before)",
                                        tofile=f"{file_path} (after)",
                                    )
                                )
                            }
                            if show_diff
                            else {}
                        ),
                    }
                    for file_path, before, after in changed
                ],
            }
        )
        if check and changed and not write:
            show.raw(
                f"{show.count(len(changed), 'file')} to rewrite for the 2026-05 decorators",
                err=True,
            )
            sys.exit(1)
        return

    if show_diff:
        for file_path, before, after in changed:
            show.raw(
                "".join(
                    unified_diff(
                        before.splitlines(keepends=True),
                        after.splitlines(keepends=True),
                        fromfile=f"{file_path} (before)",
                        tofile=f"{file_path} (after)",
                    )
                ),
                nl=False,
            )

    if write:
        show.done(f"Rewrote the decorators of {show.count(len(changed), 'file')}")
        return
    if changed:
        show.answer(
            "!",
            f"{show.count(len(changed), 'file')} to rewrite for the 2026-05 decorators",
            [("Files", "\n".join(str(file_path) for file_path, _, _ in changed))],
            next=[
                (f"phlo migrate decorators-2026-05 {path} --diff", "see every changed line"),
                (f"phlo migrate decorators-2026-05 {path} --write", "rewrite them"),
            ],
        )
        if check:
            sys.exit(1)
        return
    show.done("No file needs the 2026-05 decorator migration")


@migrate_group.command("domains")
@click.option("--domain", help="Where to put files that are in no folder for a topic.")
@click.option("--write", is_flag=True, help="Move the files and change what names them.")
@click.option("--diff", "show_diff", is_flag=True, help="Print every changed line.")
@json_option
@require_mutation_authorization("migrate.domains", when=lambda params: bool(params.get("write")))
def domains(domain: str | None, write: bool, show_diff: bool, output_json: bool) -> None:
    """Give a project one folder for each domain, in place of workflows/.

    Moves loads, models, checks, metrics and reports into domains/<domain>/, and changes the
    imports, paths, settings and commands that named the old places. No table gets another name.
    Without --write this only shows what would change.

    \b
    Examples:
        phlo migrate domains
        phlo migrate domains --diff
        phlo migrate domains --domain shop
        phlo migrate domains --write
    """
    from phlo.codemods import domains as codemod
    from phlo.config.env import resolve_project_root
    from phlo.project_layout import folder_name

    planned = codemod.plan(resolve_project_root(), folder_name(domain) if domain else None)
    if write and planned.needed:
        codemod.apply(planned)
    if output_json:
        echo_json(
            {
                "needed": planned.needed,
                "written": write and planned.needed,
                "moves": planned.moves,
                "created": sorted(planned.created),
                "removed": planned.dropped,
                "changed": [
                    {"path": edit.path, **({"diff": edit.diff()} if show_diff else {})}
                    for edit in planned.edits
                ],
                "notes": planned.notes,
            }
        )
        return
    if not planned.needed:
        show.done("This project has a folder for each domain already")
        return
    _show_domains_plan(planned, show_diff=show_diff)
    if write:
        show.done(
            "The project has a folder for each domain",
            [("Look at", planned.notes)],
            next=[
                ("git status", "look at the changes"),
                ("phlo test", "check the project"),
                ("phlo services restart", "restart the services that run"),
            ],
        )
        return
    commands = [("phlo migrate domains --write", "do it")]
    if any(new.startswith("domains/shared/") for new in planned.moves.values()):
        commands.append(
            ("phlo migrate domains --domain NAME", "say where the files in domains/shared/ go")
        )
    show.answer("!", "Nothing has changed yet", [("Look at", planned.notes)], next=commands)


def _show_domains_plan(planned: codemod_domains.Plan, *, show_diff: bool) -> None:
    if planned.moves:
        show.table(("File", "Moves to"), planned.moves.items())
        show.line()
    for title, paths in (
        ("Files to add", sorted(planned.created)),
        ("Empty files to remove", planned.dropped),
        ("Files that name the old places or commands", [edit.path for edit in planned.edits]),
    ):
        if paths:
            show.heading(title, str(len(paths)))
            for path in paths:
                show.line(f"  {path}")
            show.line()
    if show_diff:
        for edit in planned.edits:
            show.raw(edit.diff())


def _migrated_files(path: Path) -> list[tuple[Path, str, str]]:
    """Each file that needs the migration, with its source before and after."""
    changed: list[tuple[Path, str, str]] = []
    for file_path in _iter_python_files(path):
        try:
            source = file_path.read_bytes().decode("utf-8")
            migrated = migrate_decorators_2026_05_source(source)
        except RuntimeError as exc:
            raise click.ClickException(str(exc)) from exc
        except (UnicodeDecodeError, SyntaxError) as exc:
            raise user_error(
                f"{file_path} is not Python that can be read, so no file was changed: {exc}",
                reason_code="unreadable_python",
            ) from exc
        if migrated.changed:
            changed.append((file_path, source, migrated.code))
    return changed


def _iter_python_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path] if path.suffix == ".py" else []

    files: list[Path] = []
    for candidate in sorted(path.rglob("*.py")):
        if any(part in _CODEMOD_SKIP_DIRS for part in candidate.parts):
            continue
        files.append(candidate)
    return files


@migrate_group.command("validate")
@click.argument("spec_file", type=click.Path(path_type=Path, dir_okay=False))
@json_option
def validate(spec_file: Path, output_json: bool) -> None:
    """Validate a migration spec without executing."""
    try:
        spec = load_migration_spec(spec_file)
    except MigrationSpecError as exc:
        if output_json:
            echo_json({"spec": str(spec_file), "valid": False, "errors": [str(exc)]})
            sys.exit(1)
        raise user_error(str(exc)) from exc

    executor = MigrationExecutor()
    errors = executor.validate(spec, dry_run_override=True)
    if output_json:
        echo_json({"spec": str(spec_file), "valid": not errors, "errors": list(errors)})
        sys.exit(1 if errors else 0)
    if errors:
        raise user_error(f"{spec_file} is not valid", details=errors)
    show.done(
        f"{spec_file} is valid", next=[(f"phlo migrate run {spec_file} --dry-run", "try it first")]
    )


@migrate_group.command("run")
@click.argument("spec_file", type=click.Path(path_type=Path, dir_okay=False))
@click.option("--dry-run", is_flag=True, help="Validate and read without writing")
@click.option(
    "--json", "fmt", flag_value="json", default="table", help="Return a structured result."
)
@require_mutation_authorization("migrate.run", when=lambda params: not params.get("dry_run"))
def run(spec_file: Path, dry_run: bool, fmt: str) -> None:
    """Load the source that a migration spec names into its table.

    The table is created when it does not exist. Rows are written in chunks,
    one commit each, so a chunk that is refused leaves the earlier ones written.
    """
    try:
        spec = load_migration_spec(spec_file)
        result = MigrationExecutor().execute(
            spec,
            dry_run_override=True if dry_run else None,
        )
    except Exception as exc:
        # Also what the table store or the quality schema says about a chunk.
        raise user_error("the migration failed", details={"Reason": exc}) from exc

    if fmt == "json":
        show.raw(json.dumps(asdict(result), indent=2, default=str))
        return

    show.done(
        f"Migration {result.name}: {result.status}",
        [
            ("Rows", f"{result.rows_read:,} read, {result.rows_written:,} written"),
            ("Chunks", result.chunks_processed),
        ],
        took=result.duration_seconds,
    )


@migrate_group.command("list")
@click.option(
    "--directory",
    "directory",
    type=click.Path(path_type=Path, file_okay=False),
    default=None,
    help="Directory to scan (defaults: migrations/, domains/migrations/)",
)
@json_option
def list_specs(directory: Path | None, output_json: bool) -> None:
    """List available migration spec files."""
    candidates = [directory] if directory else [Path("migrations"), Path("domains/migrations")]
    files: list[Path] = []

    for root in candidates:
        if root is None or not root.exists():
            continue
        files.extend(sorted(root.glob("*.yaml")))
        files.extend(sorted(root.glob("*.yml")))

    deduped = sorted(set(files))
    if output_json:
        echo_json({"specs": [str(path) for path in deduped]})
        return
    if not deduped:
        show.line("No migration specs found.")
        return
    for path in deduped:
        show.line(str(path))


@migrate_group.command("status")
@click.option("--limit", default=10, help="Max history entries to show")
@click.option(
    "--json", "fmt", flag_value="json", default="table", help="Return a structured result."
)
def status(limit: int, fmt: str) -> None:
    """Show recent migration history."""
    entries = read_migration_history(limit=limit)
    if fmt == "json":
        show.raw(json.dumps(entries, indent=2, default=str))
        return

    if not entries:
        show.line("No data migration has run here.")
        return

    show.table(
        ("Migration", "State", "Rows read", "Rows written", "Chunks", "When"),
        [
            (
                entry.get("name", ""),
                entry.get("status", ""),
                entry.get("rows_read", 0),
                entry.get("rows_written", 0),
                entry.get("chunks_processed", 0),
                (entry.get("metadata") or {}).get("timestamp", ""),
            )
            for entry in entries
        ],
    )


@migrate_group.group("database")
def database_group() -> None:
    """phlo's own metadata database schema (ADR 0072).

    Stores apply additive steps themselves when they start. Steps that rewrite
    data need writers stopped and run through `phlo upgrade apply`, or through
    `phlo migrate database apply` when the packages are already upgraded.
    """


def _database_context(output_json: bool):
    from phlo.upgrade.engine import UpgradeContext

    return UpgradeContext(
        root=Path.cwd(),
        # The steps are the engine's own. This is what each one says of itself.
        report=(lambda message: None)
        if output_json
        else (lambda message: show.progress(message, step=False)),
    )


def _print_components(status: dict) -> None:
    rows = []
    for item in status.get("components", []):
        offline = set(item.get("offline_pending") or [])
        pending = ", ".join(
            f"{version}{' (writers stopped)' if version in offline else ''}"
            for version in item.get("pending") or []
        )
        rows.append((item["component"], item["current"], item["head"], pending or "nothing"))
    show.table(("Component", "Version", "Newest", "Still to apply"), rows)


@database_group.command("status")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable state.")
def database_status(output_json: bool) -> None:
    """Show each component's schema version against this release; changes nothing."""
    from phlo.infrastructure.container_backend import ContainerRuntimeUnavailable
    from phlo.upgrade.engine import UpgradeError, metadata_schema_status

    try:
        status = metadata_schema_status(_database_context(output_json))
    except UpgradeError as exc:
        hint = f"\nNext: {exc.hint}" if exc.hint else ""
        raise click.ClickException(f"{exc}{hint}") from exc
    except ContainerRuntimeUnavailable as exc:
        raise click.ClickException(str(exc)) from exc
    if output_json:
        show.raw(json.dumps(status, indent=2, sort_keys=True))
    else:
        _print_components(status)
        _say_database_state(str(status.get("state")))
    # Exit 1 only when stores will refuse to start until a migration runs.
    if status.get("state") == "migration-required":
        sys.exit(1)


def _say_database_state(state: str) -> None:
    show.line()
    if state == "pending":
        show.answer(
            "✓",
            "Nothing needs doing. Each store applies its additive steps when it first starts.",
        )
    elif state == "migration-required":
        show.answer(
            "✗",
            "phlo's metadata database needs a migration before its stores start",
            next=[("phlo migrate database apply", "back it up and migrate it")],
        )
    else:
        show.answer("✓", f"phlo's metadata database: {state}")


@database_group.command("apply")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable state.")
@require_mutation_authorization("migrate.database")
@show.while_working(lambda **_: "Migrating phlo's metadata database")
def database_apply(output_json: bool) -> None:
    """Back up, stop writers, apply pending steps and restart the stack."""
    from phlo.infrastructure.container_backend import ContainerRuntimeUnavailable
    from phlo.upgrade.engine import UpgradeError, migrate_metadata_schema

    try:
        result = migrate_metadata_schema(_database_context(output_json))
    except UpgradeError as exc:
        hint = f"\nNext: {exc.hint}" if exc.hint else ""
        raise click.ClickException(f"{exc}{hint}") from exc
    except ContainerRuntimeUnavailable as exc:
        raise click.ClickException(str(exc)) from exc
    if output_json:
        show.raw(json.dumps(result, indent=2, sort_keys=True))
        return
    if result["state"] == "current":
        show.done("phlo's metadata database is up to date already")
    else:
        show.done(
            "Migrated phlo's metadata database",
            [("Backup", f"{result['backup_id']}, made first")],
        )


@migrate_group.command("config")
@click.option("--write", is_flag=True, help="Rewrite phlo.yaml; without it nothing changes.")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable state.")
@click.option(
    "--expect-sha256",
    hidden=True,
    help="Internal: refuse unless the rewrite is exactly the one an upgrade plan reviewed.",
)
@require_mutation_authorization("migrate.config", when=lambda values: bool(values.get("write")))
def config_cmd(write: bool, output_json: bool, expect_sha256: str | None) -> None:
    """Bring phlo.yaml to this release's format (ADR 0073).

    Shows the rewrite as a diff and exits 1 when one is pending. `--write`
    keeps a copy of the old file in .phlo/config-backups and rewrites it,
    keeping comments. Settings the rewrite cannot decide for you are listed
    and nothing is written.
    """
    from phlo.config.migrations import ConfigFormatError, plan_config_migration
    from phlo.config.project_file import ProjectFileError, changed_names, read_project_files

    path = Path.cwd() / "phlo.yaml"
    if not path.is_file():
        raise click.ClickException("No phlo.yaml here; run this from the project directory.")
    try:
        migration = plan_config_migration(read_project_files(path.parent).texts)
    except (ConfigFormatError, ProjectFileError) as exc:
        raise click.ClickException(str(exc)) from exc
    payload = migration.to_dict()
    if migration.blockers:
        if output_json:
            show.raw(json.dumps(payload, indent=2, sort_keys=True))
        raise click.ClickException(
            "phlo.yaml needs changes the rewrite cannot make for you:\n"
            + "\n".join(f"  - {blocker}" for blocker in migration.blockers)
        )
    if write and migration.pending:
        if expect_sha256 and expect_sha256 != migration.new_sha256:
            raise click.ClickException(
                "phlo.yaml changed since the upgrade was planned; nothing was written. "
                "Plan the upgrade again."
            )
        payload["backups"] = _write_config(path.parent, migration)
        payload["state"] = "migrated"
    if output_json:
        show.raw(json.dumps(payload, indent=2, sort_keys=True))
    elif not migration.pending:
        show.done(f"phlo.yaml has format {migration.to_version} already")
    else:
        title = f"phlo.yaml from format {migration.from_version} to {migration.to_version}"
        show.heading(title)
        for step in migration.steps:
            show.line(f"  {step['version']}: {step['summary']}")
        if not migration.steps:
            show.line("  No setting changes. Only format_version is added.")
        show.raw(migration.diff())
        if write:
            show.done(
                f"Rewrote {changed_names(migration.changes)}",
                [("As it was", "\n".join(payload["backups"]))],
            )
        else:
            show.answer(
                "!",
                "Nothing has changed yet",
                next=[("phlo migrate config --write", "rewrite it, and keep a copy")],
            )
    if migration.pending and not write:
        sys.exit(1)


def _write_config(root: Path, migration: ConfigMigration) -> list[str]:
    """Keep the old files, then replace each one in one rename."""
    import os
    from datetime import UTC, datetime

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    kept = root / ".phlo" / "config-backups"
    backups = []
    for change in migration.changes:
        backup = kept / f"{change.path}.format-{migration.from_version}.{stamp}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(change.before, encoding="utf-8")
        backup.chmod((root / change.path).stat().st_mode & 0o777)
        backups.append(backup.relative_to(root).as_posix())
    # Settings first and phlo.yaml with its format number last, so that a stop halfway shows.
    for change in reversed(migration.changes):
        path = root / change.path
        staged = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        staged.write_text(change.after, encoding="utf-8")
        staged.chmod(path.stat().st_mode & 0o777)
        staged.replace(path)
    return backups


@migrate_group.command("tables")
@click.option(
    "--from", "source_name", required=True, help="Table store to copy from, for example ducklake."
)
@click.option(
    "--to",
    "target_name",
    default=None,
    help="Table store to copy into. Defaults to the project's selected table store.",
)
@click.option(
    "--table", "tables", multiple=True, help="Copy only this table (namespace.table); repeatable."
)
@click.option("--replace", is_flag=True, help="Replace target tables that already have rows.")
@click.option("--dry-run", is_flag=True, help="List the tables and row counts; copy nothing.")
@click.option(
    "--target-ref", default=None, help="Ref or branch to write on, where the target has refs."
)
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable results.")
@require_mutation_authorization("migrate.tables", when=lambda params: not params.get("dry_run"))
@show.while_working(lambda **_: "Copying tables")
def migrate_tables_cmd(
    source_name: str,
    target_name: str | None,
    tables: tuple[str, ...],
    replace: bool,
    dry_run: bool,
    target_ref: str | None,
    output_json: bool,
) -> None:
    """Copy tables from one table store to another, checking row counts.

    Use it to move a project between stacks, for example from DuckLake to
    Iceberg: select the new stack, start its services, then run
    `phlo migrate tables --from ducklake`. Current rows, schemas (NOT NULL
    included) and partitioning move; snapshot history stays in the source,
    which is never changed. Rebuild dbt models afterwards.
    """
    from phlo.exceptions import PhloConfigError
    from phlo.operations.table_migration import (
        migrate_tables,
        resolve_transfer_store,
        selected_table_store_name,
    )

    try:
        target_name = target_name or selected_table_store_name()
        source = resolve_transfer_store(source_name)
        target = resolve_transfer_store(target_name)

        def said(result: Any) -> None:
            state, about = {
                "planned": ("ready", ""),
                "copied": ("ready", show.count(result.files, "file")),
            }.get(result.state, ("failed", ""))
            rows = "?" if result.source_rows is None else f"{result.source_rows:,}"
            why = str(result.message) if state == "failed" else ""
            show.item(
                result.table_name,
                state,
                why=why,
                about=", ".join(filter(None, (f"{rows} rows", about))),
            )

        report = migrate_tables(
            source,
            target,
            source_name=source_name,
            target_name=target_name,
            tables=tables,
            replace=replace,
            dry_run=dry_run,
            target_ref=target_ref,
            progress=said,
        )
    except PhloConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    if output_json:
        show.raw(json.dumps(report.to_dict(), indent=2, default=str))
    else:
        _say_copied(report, source_name, target_name, dry_run=dry_run)
    if not report.ok:
        sys.exit(1)


def _say_copied(report: Any, source: str, target: str, *, dry_run: bool) -> None:
    views = ("Views", "Not copied. Build the models that define them on the new stack")
    failed = sum(table.state == "failed" for table in report.tables)
    copied = show.count(sum(table.state == "copied" for table in report.tables), "table")
    if dry_run:
        found = show.count(len(report.tables), "table")
        show.done(f"{found} to copy from {source} to {target}", [views], note="nothing was copied")
    elif failed:
        show.failed(
            f"{show.count(failed, 'table')} not copied from {source} to {target}",
            [
                (
                    "Not copied",
                    "\n".join(
                        f"{table.table_name}: {table.message}"
                        for table in report.tables
                        if table.state == "failed"
                    ),
                ),
                ("Copied", f"{copied}, with the same row counts"),
                views,
            ],
        )
    else:
        show.done(
            f"Copied {copied} from {source} to {target}",
            [("Checked", "The row counts match"), views],
        )


@migrate_group.group("history")
def migrate_history_group() -> None:
    """Carry run history to another stack: loaded days and run evidence.

    A new stack's orchestrator does not know what the old one loaded, so it
    shows every day as missing, and loading a day again adds its rows a second
    time to a table that appends. Run `phlo migrate history save` before you
    change stack and `phlo migrate history load` once the new one runs.
    """


_history_options = (
    click.option(
        "--orchestrator",
        default=None,
        help="Orchestrator whose history it is. Defaults to the project's own.",
    ),
    click.option(
        "--local",
        is_flag=True,
        help="Work in this process, for an orchestrator that runs on this machine (phlo dev).",
    ),
    click.option("--json", "output_json", is_flag=True, help="Emit machine-readable results."),
)


def _with_history_options(function: Any) -> Any:
    for option in reversed(_history_options):
        function = option(function)
    return function


def _run_history(
    action: str,
    orchestrator: str | None,
    local: bool,
    output_json: bool,
    *,
    if_any: bool = False,
) -> None:
    """Save or load the history where the orchestrator's record can be reached."""
    from phlo.exceptions import PhloConfigError
    from phlo.operations.run_history import restore_history, save_history

    if not local:
        from phlo.cli.commands.exports import run_in_orchestrator

        child = ["phlo", "migrate", "history", action, "--local"]
        if orchestrator:
            child += ["--orchestrator", orchestrator]
        if output_json:
            child.append("--json")
        if if_any:
            child.append("--if-any")
        status = run_in_orchestrator(child, orchestrator=orchestrator)
        if status is not None:
            if status and not output_json:
                show.note(
                    "If the orchestrator runs on this machine (phlo dev), add --local.", err=True
                )
            sys.exit(status)
    try:
        if action == "save":
            report = save_history(orchestrator, if_any=if_any)
        else:
            report = restore_history(orchestrator)
    except PhloConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    if output_json:
        echo_json(report.to_dict())
    elif action == "save":
        show.done(
            f"Saved the history of {show.count(report.assets, 'asset')}",
            [
                ("From", report.orchestrator),
                ("Loads", report.loads),
                ("Runs", f"{report.runs}, with their evidence"),
                ("File", report.path),
            ],
        )
    else:
        known = "; it had the rest already" if report.new_loads < report.loads else ""
        show.done(
            f"Gave {report.orchestrator} the saved history",
            [
                ("Loads", f"{report.new_loads} of {report.loads}{known}"),
                ("Runs", f"{report.runs}, with {report.new_records} new evidence records"),
            ],
        )


@migrate_history_group.command("save")
@_with_history_options
@click.option(
    "--if-any", is_flag=True, help="Save an empty history when the orchestrator never ran."
)
@require_mutation_authorization("migrate.history")
def migrate_history_save_cmd(
    orchestrator: str | None, local: bool, output_json: bool, if_any: bool
) -> None:
    """Save which days are loaded, and the run evidence, in the project's files.

    Run it on the stack you are leaving, while its orchestrator is still
    there. It replaces an earlier save and changes nothing else.
    """
    _run_history("save", orchestrator, local, output_json, if_any=if_any)


@migrate_history_group.command("load")
@_with_history_options
@require_mutation_authorization("migrate.history")
def migrate_history_load_cmd(orchestrator: str | None, local: bool, output_json: bool) -> None:
    """Give the saved history to the stack this project runs on now.

    The orchestrator records each load as done, at the time it really
    happened, without running anything. What it already has stays, so running
    this twice is harmless.
    """
    _run_history("load", orchestrator, local, output_json)


@migrate_group.command("stack")
@click.argument("target", required=False)
@click.option("--check", "check_only", is_flag=True, help="Say what would change; change nothing.")
@click.option("--undo", is_flag=True, help="Return to the stack of the last move.")
@click.option(
    "--replace", is_flag=True, help="Replace tables the new stack already has from an earlier move."
)
@click.option(
    "--ignore-sql", is_flag=True, help="Move although some SQL reads differently on the new engine."
)
@click.option("--yes", "-y", is_flag=True, help="Do not ask before moving.")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable results.")
@require_mutation_authorization("migrate.stack", when=lambda params: not params.get("check_only"))
@show.while_working(
    lambda target, check_only, **_: (
        None if check_only else f"Moving to {target}" if target else "Moving back"
    )
)
def migrate_stack_cmd(
    target: str | None,
    check_only: bool,
    undo: bool,
    replace: bool,
    ignore_sql: bool,
    yes: bool,
    output_json: bool,
) -> None:
    """Move this project to another stack: its tables, loaded days and views.

    TARGET is a stack `phlo init --stack` knows. The command checks that your
    SQL and settings work there, installs its packages, copies every table and
    reads it back, tells the new orchestrator which days are loaded, creates
    the views and starts the new stack. If a step fails, the project is put
    back as it was.

    The old stack's data is never changed, so `--undo` returns to it until the
    new stack has loaded something. After that, move back with this command.
    """
    from phlo.cli.commands.migrate_stack import run_move, run_undo
    from phlo.operations.stack_move import StackMoveError

    if undo == bool(target):
        raise click.UsageError("Name the stack to move to, or pass --undo.")
    try:
        if undo:
            run_undo(yes=yes, output_json=output_json)
        else:
            run_move(
                str(target),
                check_only=check_only,
                replace=replace,
                ignore_sql=ignore_sql,
                yes=yes,
                output_json=output_json,
            )
    except StackMoveError as exc:
        raise click.ClickException("\n".join([str(exc), *exc.suggestions])) from exc


@migrate_group.command("stacks")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable results.")
def migrate_stacks_cmd(output_json: bool) -> None:
    """Show which stack this project is on, and what moving to the others means.

    Changes nothing. `phlo migrate stack` moves the project.
    """
    from phlo.cli.commands.stack_overview import describe, overview
    from phlo.config.env import resolve_project_root

    found = overview(resolve_project_root())
    if output_json:
        echo_json(found)
    else:
        describe(found)


@migrate_group.command("stack-check", hidden=True)
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable results.")
def migrate_stack_check_cmd(output_json: bool) -> None:
    """Check that the installed packages can do what the assets ask for.

    Also says in which service's container the assets run on this stack, if any.
    """
    from phlo.config.env import resolve_project_root
    from phlo.operations.stack_checks import unsupported_policies
    from phlo.orchestrators.selection import get_active_orchestrator

    problems = unsupported_policies(resolve_project_root())
    if problems:
        raise click.ClickException("\n".join(problems))
    service = get_active_orchestrator().exec_service_name()
    if output_json:
        echo_json({"exec_service": service})
    else:
        show.line(f"Assets run in: {service or 'this environment'}")


@migrate_group.command("stack-export", hidden=True)
@click.argument("move_id")
@click.option("--history", is_flag=True)
@require_mutation_authorization("migrate.stack")
def migrate_stack_export_cmd(move_id: str, history: bool) -> None:
    """Export a move's tables and history; runs with the old stack's settings."""
    from phlo.config.env import resolve_project_root
    from phlo.operations.stack_copy import export_from_old_stack

    _exit_for_tables(export_from_old_stack(resolve_project_root(), move_id, history=history))


@migrate_group.command("stack-import", hidden=True)
@click.argument("move_id")
@click.option("--replace", is_flag=True)
@require_mutation_authorization("migrate.stack")
def migrate_stack_import_cmd(move_id: str, replace: bool) -> None:
    """Load a move's tables, history and views; runs with the new stack's settings."""
    from phlo.config.env import resolve_project_root
    from phlo.operations.stack_copy import import_into_new_stack

    _exit_for_tables(import_into_new_stack(resolve_project_root(), move_id, replace=replace))


def _exit_for_tables(result: dict[str, Any]) -> None:
    if any(table["state"] == "failed" for table in result["tables"]):
        sys.exit(1)


def _add_schema_migrations() -> None:
    from phlo.cli.commands.schema_migrate import schema_migrate_group

    migrate_group.add_command(schema_migrate_group)


_add_schema_migrations()
