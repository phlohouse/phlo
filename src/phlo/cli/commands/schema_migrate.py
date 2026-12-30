"""Schema migration CLI commands.

Provides commands to diff, plan, apply, and inspect schema migrations
between quality provider schemas and storage tables.

Imported by phlo.cli.main and by phlo_dagster's schema-contract framework.
Builds migrations on phlo.schema_migration planning and phlo.application.discovery.
"""

from __future__ import annotations

import json
import re
import sys
from contextvars import ContextVar
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import click
from rich.console import Console
from rich.table import Table

from phlo.application.discovery import discover_capabilities
from phlo.capabilities.asset_roles import is_ingestion, is_transform, landed_tables
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.resolver import (
    configured_capability_name,
    list_capabilities,
    resolve_capability,
)
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import (
    confirm_action,
    echo_json,
    json_envelope,
    json_option,
    only_looks,
    user_error,
)
from phlo.logging import get_logger
from phlo.schema_migration import artifacts
from phlo.schema_migration.instructions import (
    MigrationInstructionError,
    resolve_migration_instructions,
)
from phlo.schema_migration.planning import (
    SchemaMigrationPlanningError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from phlo.capabilities.specs import SchemaMigrationPlan, SchemaMigrationSpec

console = Console()
logger = get_logger(__name__)

# Set while one contract refresh runs: capabilities were discovered once at its
# start, so each table must not rediscover every plugin (and rebuild every dbt
# model spec) again.
_CAPABILITIES_DISCOVERED: ContextVar[bool] = ContextVar(
    "schema_migrate_capabilities_discovered", default=False
)


# Set while one contract refresh runs: the native schemas found on its first
# table, reused for the others. Discovery imports every schema module under the
# project's pipelines, which costs the same for each table.
_REFRESH_SCHEMAS: ContextVar[dict[str, Any] | None] = ContextVar(
    "schema_migrate_refresh_schemas", default=None
)


def _native_schemas(provider: Any) -> dict[str, Any]:
    """The provider's native schemas, discovered once per contract refresh."""
    cache = _REFRESH_SCHEMAS.get()
    if cache is None:
        return provider.discover_schemas()
    if "schemas" not in cache:
        cache["schemas"] = provider.discover_schemas()
    return cache["schemas"]


def _discover(discover: Callable[[], None]) -> None:
    """Discover capabilities unless the enclosing refresh already did."""
    if not _CAPABILITIES_DISCOVERED.get():
        discover()


def _resolve_migrator() -> SchemaMigrationSpec:
    """Select a schema migrator while retaining its registered name and provider."""
    from phlo.application.discovery import discover_capabilities

    _discover(discover_capabilities)

    registry = get_capability_registry()
    migrators = registry.list("schema_migrator")
    if not migrators:
        raise click.ClickException(
            "No schema migrator registered. Install a storage package (e.g. phlo-iceberg) that implements SchemaMigrator."
        )

    migrators_by_name = {migrator.name: migrator for migrator in migrators}

    configured_migrator = configured_capability_name("schema_migrator")
    if configured_migrator:
        selected = migrators_by_name.get(configured_migrator)
        if selected is None:
            available = list_capabilities("schema_migrator")
            raise click.ClickException(
                f"Configured schema migrator '{configured_migrator}' is not registered. Available schema migrators: {available}"
            )
        return selected

    default_table_store = configured_capability_name("table_store")
    if default_table_store:
        selected = migrators_by_name.get(default_table_store)
        if selected is not None:
            return selected
        raise click.ClickException(
            f"Tables in {default_table_store} have no schema migrations to plan or apply. A load "
            "changes their columns itself when the asset sets on_schema_change."
        )

    if len(migrators) == 1:
        return migrators[0]

    available = list_capabilities("schema_migrator")
    table_store_options = list_capabilities("table_store")
    details = [
        "Multiple schema migrators are registered and none was selected.",
        "Configure `schema_migrator` directly or set a matching default `table_store`.",
    ]
    details.append(f"Available schema migrators: {available}")
    if table_store_options:
        details.append(f"Available table stores: {table_store_options}")
    raise click.ClickException("\n".join(details))


def _resolve_extractor() -> Any:
    """Resolve the installed schema discovery capability."""
    _discover(discover_capabilities)
    resolution = resolve_capability("schema_discovery")
    return resolution.provider if resolution is not None else None


def _discover_schema_for_table(table_name: str) -> Any:
    """Discover the native schema associated with a table through a capability."""
    provider = _resolve_extractor()
    if provider is None:
        return None
    schemas = _native_schemas(provider)
    namespace, _, short_name = table_name.rpartition(".")
    table = "".join(_words(short_name))
    extra = _NAME_EXTRAS | set(_words(namespace))

    def cores(name: str) -> set[str]:
        """The name without none, some or all of what a class adds around its table's name."""
        words = _words(name)
        return {
            "".join(words[start:end])
            for start in range(len(words))
            for end in range(start + 1, len(words) + 1)
            if extra.issuperset([*words[:start], *words[end:]])
        }

    # The closest kind of match wins: the same name, then the same name with
    # something around it (RawOrdersSchema), then one of them in the plural.
    for matches in (
        [name for name in schemas if "".join(_words(name)) == table],
        [name for name in schemas if table in cores(name)],
        [name for name in schemas if _singular(table) in {_singular(core) for core in cores(name)}],
    ):
        if len(matches) > 1:
            raise click.ClickException(
                f"More than one quality schema fits {table_name}: {', '.join(sorted(matches))}. "
                "Name the one to use with --schema-class."
            )
        if matches:
            return schemas[matches[0]]
    return None


# What a class name adds to its table's name, at the start or the end.
_NAME_EXTRAS = frozenset(
    {
        "raw",
        "bronze",
        "silver",
        "gold",
        "stg",
        "staging",
        "schema",
        "model",
        "table",
        "contract",
        "fact",
        "fct",
        "dim",
        "mart",
    }
)


def _words(name: str) -> list[str]:
    """``RawOrderLines`` and ``raw_order_lines`` as their words, in lower case."""
    return [
        word.lower() for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^\W\d_]+", name)
    ]


def _singular(text: str) -> str:
    if text.endswith("ies"):
        return text[:-3] + "y"
    return text[:-1] if text.endswith("s") else text


class NoQualitySchema(click.ClickException):
    """No quality schema of the project fits the table."""

    def __init__(self, table_name: str) -> None:
        super().__init__(
            f"No quality schema found for table: {table_name}. Name one with --schema-class."
        )


def _resolve_desired_schema(
    table_name: str, schema_class: str | None
) -> tuple[SchemaMigrationSpec, Any, Any]:
    """Resolve the selected migrator spec, desired schema, and native schema class."""
    selected = _resolve_migrator()
    extractor = _resolve_extractor()

    if extractor is None:
        raise click.ClickException(
            "schema_discovery capability is unavailable. Install a package that supplies schema discovery."
        )

    native_schema = _find_native_schema(table_name, schema_class)
    if native_schema is None:
        raise NoQualitySchema(table_name)

    try:
        desired = extractor.extract(native_schema)
    except Exception as exc:
        name = getattr(native_schema, "__name__", native_schema)
        raise click.ClickException(f"Quality schema {name} cannot be read: {exc}") from exc
    return selected, desired, native_schema


def _build_migration_plan(
    *,
    table_name: str,
    schema_class: str | None,
    migration_file: Path | None,
    rename: tuple[str, ...],
) -> tuple[Any, SchemaMigrationPlan]:
    """Resolve the selected migrator and build a plan from CLI inputs."""
    try:
        instructions = resolve_migration_instructions(
            table_name=table_name,
            migration_file=migration_file,
            rename_flags=rename,
        )
    except MigrationInstructionError as exc:
        raise click.ClickException(str(exc)) from exc

    selected, desired, _ = _resolve_desired_schema(table_name, schema_class)
    migrator = cast(Any, selected.provider)
    try:
        plan = migrator.diff_schema(
            table_name=table_name,
            desired=desired,
            instructions=instructions,
        )
    except SchemaMigrationPlanningError as exc:
        raise click.ClickException(str(exc)) from exc
    except Exception as exc:
        if _is_missing_table_error(exc):
            raise _no_such_table(table_name) from exc
        raise
    return migrator, plan


def _no_such_table(table_name: str) -> click.ClickException:
    return user_error(
        f"There is no table {table_name} to migrate. Load it first, or check its name.",
        run="phlo tables list",
        reason_code="table_not_found",
    )


def _ensure_plan_supported(migrator: Any, plan: SchemaMigrationPlan) -> None:
    """Refuse to apply unsupported explicit change types."""
    if not hasattr(migrator, "supported_changes"):
        return
    supported = migrator.supported_changes()
    unsupported = sorted(
        f"{change.change_type} of {change.field_name}"
        for change in plan.changes
        if change.change_type not in supported
    )
    if not unsupported:
        return
    rendered = ", ".join(unsupported)
    raise user_error(
        "Schema migration plan contains unsupported change type(s) for the selected "
        f"schema migrator: {rendered}. The plan says what to do instead.",
        run="phlo migrate schema plan",
    )


def _select_default_table_store_name() -> str | None:
    """Return the selected default table-store name, if available."""
    resolution = resolve_capability("table_store")
    return resolution.name if resolution is not None else None


def _ingestion_assets_for_table(table_name: str) -> list[Any]:
    """Return the ingestion assets that declare they land ``table_name``.

    Any ingestion plugin qualifies by declaring its stage and landed tables
    (see :mod:`phlo.capabilities.asset_roles`); the engine is never checked.
    """
    short_name = table_name.split(".")[-1]
    return [
        asset
        for asset in get_capability_registry().list("asset")
        if is_ingestion(asset) and {short_name, table_name} & set(landed_tables(asset))
    ]


def _collect_quality_checks(table_name: str) -> list[dict[str, Any]]:
    """Collect registered check metadata associated with a table asset."""
    asset_keys = {asset.key for asset in _ingestion_assets_for_table(table_name)}
    checks: list[dict[str, Any]] = []
    for check in get_capability_registry().list("check"):
        if check.asset_key not in asset_keys:
            continue
        tags = dict(check.tags)
        consumers = tags.get("contract_consumers", "")
        contract_consumers = [c for c in consumers.split(",") if c]
        contract_sla: dict[str, Any] | None = None
        raw_sla = tags.get("contract_sla")
        if raw_sla:
            try:
                parsed = json.loads(raw_sla)
                if isinstance(parsed, dict):
                    contract_sla = parsed
            except json.JSONDecodeError:
                contract_sla = None
        checks.append(
            {
                "name": check.name,
                "severity": check.severity,
                "blocking": check.blocking,
                "description": check.description,
                "tags": tags,
                "owner": tags.get("contract_owner"),
                "consumers": contract_consumers,
                "sla": contract_sla,
            }
        )
    return checks


def _collect_contract_metadata(table_name: str) -> dict[str, Any]:
    """Collect owner/consumer/SLA metadata for a table contract."""
    owner: str | None = None
    consumers: list[dict[str, Any]] = []
    sla: dict[str, Any] | None = None

    for asset in _ingestion_assets_for_table(table_name):
        asset_owner = asset.metadata.get("owner")
        if isinstance(asset_owner, str) and asset_owner:
            owner = asset_owner

        asset_consumers = asset.metadata.get("consumers")
        if isinstance(asset_consumers, list):
            consumers = [c for c in asset_consumers if isinstance(c, dict)]

        asset_sla = asset.metadata.get("sla")
        if isinstance(asset_sla, dict):
            sla = asset_sla
        break

    return {"owner": owner, "consumers": consumers, "sla": sla}


def _collect_transform_refs(table_name: str) -> list[str]:
    """Collect transform asset refs that likely depend on the table."""
    short_name = table_name.split(".")[-1]
    sources = {short_name} | {asset.key for asset in _ingestion_assets_for_table(table_name)}
    refs: list[str] = []
    for asset in get_capability_registry().list("asset"):
        if not is_transform(asset):
            continue
        if sources & set(asset.deps or []):
            refs.append(asset.key)
    return sorted(set(refs))


def export_contract_for_table(
    *,
    table_name: str,
    schema_class: str | None = None,
    output_path: Path | None = None,
    force: bool = False,
) -> Path:
    """Export a schema contract for a table and return output path."""
    selected, desired, native_schema = _resolve_desired_schema(table_name, schema_class)
    migration_plan = selected.provider.diff_schema(table_name=table_name, desired=desired)
    now = datetime.now(UTC).isoformat()

    contract = {
        "contract_version": artifacts.CONTRACT_VERSION,
        "generated_at": now,
        "table_name": table_name,
        "asset_key": next((asset.key for asset in _ingestion_assets_for_table(table_name)), None),
        "schema_class": getattr(native_schema, "__name__", None),
        "table_store": _select_default_table_store_name(),
        "schema_migrator": selected.name,
        "normalized_schema": asdict(desired),
        "migration_plan": asdict(migration_plan),
        "contract_metadata": _collect_contract_metadata(table_name),
        "quality_checks": _collect_quality_checks(table_name),
        "transform_refs": _collect_transform_refs(table_name),
    }
    return artifacts.write_contract(contract, output_path=output_path, force=force)


def _is_missing_table_error(exc: BaseException) -> bool:
    """Return whether a schema refresh failed because the table is not available yet."""
    try:
        from pyiceberg.exceptions import NoSuchIdentifierError, NoSuchTableError
    except Exception:
        # pyiceberg is an optional dependency; when its exceptions are
        # unavailable, classify by exception name and message text instead.
        missing_error_types: tuple[type[BaseException], ...] = ()
    else:
        missing_error_types = (NoSuchIdentifierError, NoSuchTableError)

    if missing_error_types and isinstance(exc, missing_error_types):
        return True

    exc_name = type(exc).__name__
    message = str(exc).lower()
    return (
        exc_name in {"NoSuchIdentifierError", "NoSuchTableError"}
        or "table does not exist" in message
        or "missing namespace or invalid identifier" in message
    )


def _selected_asset_keys(selection: str) -> set[str] | None:
    """Return the asset keys a plain key selection names, or None for an expression.

    ``a,b`` and ``group/name`` name assets; a selection with ``:``, ``*``,
    ``+`` or spaces (``group:x``, ``a*``) is an expression only Dagster resolves.
    """
    parts = [part.strip() for part in selection.split(",")]
    if not selection or any(not part or any(char in part for char in ":*+ ()") for part in parts):
        return None
    return {part.replace("/", ".") for part in parts}


def refresh_contracts_for_selection(
    *,
    selection: str | None = None,
    force: bool = True,
) -> int:
    """Refresh contracts for a materialization selection. Returns write count."""
    discover_capabilities()
    discovered = _CAPABILITIES_DISCOVERED.set(True)
    schemas = _REFRESH_SCHEMAS.set({})
    try:
        return _refresh_contracts(selection=selection, force=force)
    finally:
        _REFRESH_SCHEMAS.reset(schemas)
        _CAPABILITIES_DISCOVERED.reset(discovered)


def _refresh_contracts(*, selection: str | None, force: bool) -> int:
    registry = get_capability_registry()
    if not registry.list("schema_migrator"):
        return 0
    selection_value = (selection or "").strip()
    ingestion_assets = [asset for asset in registry.list("asset") if is_ingestion(asset)]
    # A selection naming assets refreshes only the tables those of them that
    # are ingestion assets land (none for a transform-only selection); an
    # expression refreshes every table an ingestion asset declares.
    keys = _selected_asset_keys(selection_value)
    selected = (
        ingestion_assets
        if keys is None
        else [asset for asset in ingestion_assets if asset.key in keys]
    )
    candidate_tables = {table for asset in selected for table in landed_tables(asset)}

    refreshed_count = 0
    for table in sorted(candidate_tables):
        # Each table resolves against two candidate names: namespace-resolved
        # first, then the bare name. The first candidate that exports cleanly
        # wins; a missing table skips the candidate instead of failing.
        table_candidates = [table]
        if "." not in table:
            namespace_resolver = _resolve_namespace_resolver()
            if namespace_resolver is None:
                raise click.ClickException("namespace_resolver capability is unavailable.")
            table_candidates.insert(0, namespace_resolver.resolve_namespace(table))

        for candidate in table_candidates:
            try:
                export_contract_for_table(table_name=candidate, force=force)
            except SystemExit:
                raise
            except NoQualitySchema:
                # Nothing failed: a load may have no schema, or keep it beside the load.
                logger.debug("schema_contract_refresh_skipped_no_schema", table_name=candidate)
                continue
            except Exception as exc:
                if _is_missing_table_error(exc):
                    logger.debug(
                        "schema_contract_refresh_skipped_table_missing",
                        table_name=candidate,
                        selection=selection_value or None,
                    )
                    continue
                logger.warning(
                    "schema_contract_refresh_failed",
                    table_name=candidate,
                    selection=selection_value or None,
                    exc_info=True,
                )
                continue
            refreshed_count += 1
            break
    return refreshed_count


@click.group("schema", cls=PhloGroup)
def schema_migrate_group() -> None:
    """Migrate a storage table to match its quality schema."""


@schema_migrate_group.command()
@click.argument("table_name")
@click.option(
    "--schema-class", default=None, help="Pandera schema class name (auto-detected if omitted)"
)
@click.option(
    "--migration-file",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="Migration instruction YAML (default: .phlo/migrations/<table>.yaml)",
)
@click.option(
    "--rename",
    multiple=True,
    help="Explicit rename instruction in old_name=new_name form. May be repeated.",
)
@click.option(
    "--json", "fmt", flag_value="json", default="table", help="Return a structured result."
)
@only_looks
def diff(
    table_name: str,
    schema_class: str | None,
    migration_file: Path | None,
    rename: tuple[str, ...],
    fmt: str,
) -> None:
    """Show pending schema changes between quality schema and storage table.

    Examples:
        phlo migrate schema diff warehouse.customers
        phlo migrate schema diff warehouse.customers --schema-class CustomerSchema
        phlo migrate schema diff warehouse.customers --json
    """
    _, migration_plan = _build_migration_plan(
        table_name=table_name,
        schema_class=schema_class,
        migration_file=migration_file,
        rename=rename,
    )

    if fmt == "json":
        click.echo(json.dumps(asdict(migration_plan), indent=2))
        return

    if not migration_plan.changes:
        console.print(f"[green]No schema changes detected for {table_name}[/green]")
        return

    _render_plan(migration_plan)


@schema_migrate_group.command()
@click.argument("table_name")
@click.option(
    "--schema-class", default=None, help="Pandera schema class name (auto-detected if omitted)"
)
@click.option(
    "--migration-file",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="Migration instruction YAML (default: .phlo/migrations/<table>.yaml)",
)
@click.option(
    "--rename",
    multiple=True,
    help="Explicit rename instruction in old_name=new_name form. May be repeated.",
)
@click.option(
    "--json", "fmt", flag_value="json", default="table", help="Return a structured result."
)
def plan(
    table_name: str,
    schema_class: str | None,
    migration_file: Path | None,
    rename: tuple[str, ...],
    fmt: str,
) -> None:
    """Generate a migration plan for a table.

    Examples:
        phlo migrate schema plan warehouse.customers
    """
    _, migration_plan = _build_migration_plan(
        table_name=table_name,
        schema_class=schema_class,
        migration_file=migration_file,
        rename=rename,
    )

    if fmt == "json":
        click.echo(json.dumps(asdict(migration_plan), indent=2))
        return

    if not migration_plan.changes:
        console.print(f"[green]No migration needed for {table_name}[/green]")
        return

    _render_plan(migration_plan)

    if migration_plan.recommendations:
        console.print("\n[bold]Recommendations:[/bold]")
        for rec in migration_plan.recommendations:
            console.print(f"  • {rec}")


@schema_migrate_group.command(cls=PhloCommand)
@click.argument("table_name")
@click.option(
    "--schema-class", default=None, help="Pandera schema class name (auto-detected if omitted)"
)
@click.option(
    "--migration-file",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="Migration instruction YAML (default: .phlo/migrations/<table>.yaml)",
)
@click.option(
    "--rename",
    multiple=True,
    help="Explicit rename instruction in old_name=new_name form. May be repeated.",
)
@click.option(
    "--json", "output_json", is_flag=True, help="Emit the migration plan and outcome as JSON."
)
@click.option(
    "--non-interactive", is_flag=True, help="Never prompt; require --yes for breaking changes."
)
@click.option("--yes", is_flag=True, help="Auto-approve breaking changes")
@click.option("--dry-run", is_flag=True, help="Show what would be applied without executing")
@require_mutation_authorization(
    "schema_migrate.apply",
    when=lambda params: not params.get("dry_run"),
)
def apply(
    table_name: str,
    schema_class: str | None,
    migration_file: Path | None,
    rename: tuple[str, ...],
    yes: bool,
    dry_run: bool,
    output_json: bool = False,
    non_interactive: bool = False,
) -> None:
    """Apply schema migration to a storage table.

    Safe changes are applied automatically. Breaking changes require
    confirmation (or --yes to skip the prompt).

    Examples:
        phlo migrate schema apply warehouse.customers
        phlo migrate schema apply warehouse.customers --yes
        phlo migrate schema apply warehouse.customers --dry-run
    """
    migrator, migration_plan = _build_migration_plan(
        table_name=table_name,
        schema_class=schema_class,
        migration_file=migration_file,
        rename=rename,
    )

    payload = {"table_name": table_name, "plan": asdict(migration_plan)}
    if not migration_plan.changes:
        if output_json:
            click.echo(json_envelope(data={**payload, "applied": False}, reason_code="no_changes"))
        else:
            console.print(f"[green]No migration needed for {table_name}[/green]")
        return

    _ensure_plan_supported(migrator, migration_plan)
    if not output_json:
        _render_plan(migration_plan)

    if dry_run:
        if output_json:
            click.echo(
                json_envelope(
                    data={**payload, "applied": False}, status="planned", reason_code="dry_run"
                )
            )
        else:
            console.print("\n[yellow]Dry run — no changes applied.[/yellow]")
        return

    if migration_plan.requires_approval:
        # No at the prompt cancels (exit 130); without a terminal --yes is required.
        confirm_action(
            "Apply breaking changes?",
            yes=yes,
            non_interactive=non_interactive or output_json,
            abort=True,
        )

    try:
        result = migrator.apply_plan(plan=migration_plan, approved=True)
    except Exception as exc:
        logger.exception("schema_migrate_apply_failed", table_name=table_name)
        raise click.ClickException(f"Migration failed: {exc}") from exc
    if output_json:
        click.echo(
            json_envelope(
                data={**payload, "applied": True, "result": result}, reason_code="migration_applied"
            )
        )
    else:
        console.print("\n[green]Migration applied successfully.[/green]")
        for key, value in result.items():
            console.print(f"  {key}: {value}")


@schema_migrate_group.command()
@click.argument("table_name")
@click.option("--limit", default=10, help="Max history entries to show")
@click.option(
    "--json", "fmt", flag_value="json", default="table", help="Return a structured result."
)
@only_looks
def history(table_name: str, limit: int, fmt: str) -> None:
    """Show schema version history for a table.

    Examples:
        phlo migrate schema history warehouse.customers
        phlo migrate schema history warehouse.customers --limit 5
        phlo migrate schema history warehouse.customers --json
    """
    migrator = _resolve_migrator().provider

    try:
        entries = migrator.get_schema_history(table_name=table_name, limit=limit)
    except Exception as exc:
        if _is_missing_table_error(exc):
            raise _no_such_table(table_name) from exc
        console.print(f"[red]Could not load schema history for {table_name}: {exc}[/red]")
        sys.exit(1)

    if fmt == "json":
        click.echo(json.dumps(entries, indent=2, default=str))
        return

    if not entries:
        console.print(f"[yellow]No schema history found for {table_name}[/yellow]")
        return

    table = Table(title=f"Schema History: {table_name}")
    table.add_column("Snapshot", style="cyan")
    table.add_column("Timestamp", style="green")
    table.add_column("Summary", style="dim")

    for entry in entries:
        timestamp = entry.get("timestamp")
        if timestamp is None:
            timestamp = entry.get("timestamp_ms", "")
        table.add_row(
            str(entry.get("snapshot_id", "")),
            str(timestamp),
            str(entry.get("summary", "")),
        )

    console.print(table)


@schema_migrate_group.command("export-contract")
@click.argument("table_name")
@click.option(
    "--schema-class", default=None, help="Pandera schema class name (auto-detected if omitted)"
)
@click.option(
    "--output",
    "output_path",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="Contract output path (default: .phlo/contracts/<table>.json)",
)
@click.option("--force", is_flag=True, help="Overwrite existing output file")
@json_option
@require_mutation_authorization("schema_migrate.export_contract")
def export_contract(
    table_name: str,
    schema_class: str | None,
    output_path: Path | None,
    force: bool,
    output_json: bool,
) -> None:
    """Export a phlo contract snapshot for a table."""
    try:
        destination = export_contract_for_table(
            table_name=table_name,
            schema_class=schema_class,
            output_path=output_path,
            force=force,
        )
    except FileExistsError as exc:
        if output_json:
            raise user_error(str(exc), reason_code="file_exists") from exc
        console.print(f"[red]{exc}[/red]")
        sys.exit(1)
    except Exception as exc:
        if _is_missing_table_error(exc):
            raise _no_such_table(table_name) from exc
        raise

    if output_json:
        echo_json({"table": table_name, "contract": str(destination)})
        return
    console.print(f"[green]Exported contract:[/green] {destination}")


@schema_migrate_group.command("scaffold-yaml")
@click.argument("table_name")
@click.option(
    "--from-contract",
    "contract_path",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="Path to contract JSON (default: .phlo/contracts/<table>.json)",
)
@click.option(
    "--output",
    "output_path",
    type=click.Path(path_type=Path, dir_okay=False),
    default=None,
    help="YAML output path (default: .phlo/migrations/<table>.yaml)",
)
@click.option("--force", is_flag=True, help="Overwrite existing output file")
@json_option
@require_mutation_authorization("schema_migrate.scaffold_yaml")
def scaffold_yaml(
    table_name: str,
    contract_path: Path | None,
    output_path: Path | None,
    force: bool,
    output_json: bool,
) -> None:
    """Generate migration scaffold YAML from a phlo contract."""
    try:
        destination = artifacts.scaffold_contract(
            table_name=table_name,
            contract_path=contract_path,
            resolve_migrator=lambda: _resolve_migrator().provider,
            output_path=output_path,
            force=force,
        )
    except (
        FileNotFoundError,
        ValueError,
        json.JSONDecodeError,
        TypeError,
        FileExistsError,
        Exception,
    ) as exc:
        if output_json:
            raise user_error(str(exc), reason_code="scaffold_failed") from exc
        console.print(f"[red]{exc}[/red]")
        sys.exit(1)

    if output_json:
        echo_json({"table": table_name, "scaffold": str(destination)})
        return
    console.print(f"[green]Generated migration scaffold:[/green] {destination}")


@schema_migrate_group.command("scaffold-yaml-recent")
@click.option(
    "--since-hours",
    type=int,
    default=24,
    show_default=True,
    help="Only include contracts modified in the last N hours",
)
@click.option(
    "--limit",
    type=int,
    default=None,
    help="Maximum number of contract additions to scaffold",
)
@click.option("--force", is_flag=True, help="Overwrite existing output files")
@json_option
@require_mutation_authorization("schema_migrate.scaffold_yaml_recent")
def scaffold_yaml_recent(
    since_hours: int, limit: int | None, force: bool, output_json: bool
) -> None:
    """Generate migration scaffold YAML files for recent .phlo/contracts additions."""
    if since_hours < 0:
        console.print("[red]--since-hours must be >= 0[/red]")
        sys.exit(1)
    if limit is not None and limit <= 0:
        console.print("[red]--limit must be > 0[/red]")
        sys.exit(1)

    contract_paths = artifacts.list_recent_contract_paths(
        since_hours=since_hours,
        limit=limit,
    )
    if not contract_paths:
        if output_json:
            echo_json({"scaffolds": [], "errors": []})
            return
        console.print("[yellow]No recent contracts found in .phlo/contracts[/yellow]")
        return

    generated_count = 0
    errors: list[str] = []
    scaffolds: list[dict[str, str]] = []
    for contract_path in contract_paths:
        try:
            destination = artifacts.scaffold_contract(
                contract_path=contract_path,
                resolve_migrator=lambda: _resolve_migrator().provider,
                force=force,
            )
            generated_count += 1
            scaffolds.append({"scaffold": str(destination), "contract": str(contract_path)})
            if not output_json:
                console.print(
                    f"[green]Generated migration scaffold:[/green] {destination} "
                    f"(from {contract_path})"
                )
        except (
            FileNotFoundError,
            ValueError,
            json.JSONDecodeError,
            TypeError,
            FileExistsError,
            Exception,
        ) as exc:
            message = f"{contract_path}: {exc}"
            errors.append(message)
            if not output_json:
                console.print(f"[yellow]Skipping contract due to error:[/yellow] {message}")

    if output_json:
        echo_json({"scaffolds": scaffolds, "errors": errors})
        sys.exit(1 if errors else 0)

    console.print(f"[green]Generated {generated_count} migration scaffolds.[/green]")
    if errors:
        console.print(
            f"[red]Encountered {len(errors)} errors while scaffolding recent contracts.[/red]"
        )
        for error in errors:
            console.print(f"- {error}")
        sys.exit(1)


def _find_native_schema(table_name: str, schema_class: str | None) -> Any:
    """Find the native quality schema for a table."""
    provider = _resolve_extractor()
    if provider is None:
        return None
    candidates = _native_schemas(provider)
    if schema_class:
        if schema_class in candidates:
            return candidates[schema_class]

        # Support module-qualified references (e.g. domains.demo.schemas.RawSchema)
        short_name = schema_class.split(".")[-1]
        if short_name in candidates:
            return candidates[short_name]

        console.print(f"[red]Schema class not found: {schema_class}[/red]")
        return None

    return _discover_schema_for_table(table_name)


def _resolve_namespace_resolver() -> Any:
    """Resolve the installed namespace resolution capability."""
    _discover(discover_capabilities)
    resolution = resolve_capability("namespace_resolver")
    return resolution.provider if resolution is not None else None


def _render_plan(plan: Any) -> None:
    """Render a SchemaMigrationPlan as a rich table."""
    classification_colors = {
        "safe": "green",
        "warning": "yellow",
        "breaking": "red",
    }
    color = classification_colors.get(plan.classification, "white")

    console.print(f"\n[bold]Migration Plan: {plan.table_name}[/bold]")
    console.print(f"Classification: [{color}]{plan.classification}[/{color}]")
    console.print(f"Requires approval: {'Yes' if plan.requires_approval else 'No'}\n")

    table = Table()
    table.add_column("Field", style="cyan")
    table.add_column("Change", style="magenta")
    table.add_column("Old", style="dim")
    table.add_column("New", style="dim")
    table.add_column("Classification")

    for change in plan.changes:
        c_color = classification_colors.get(change.classification, "white")
        table.add_row(
            change.field_name,
            change.change_type,
            change.old_value or "",
            change.new_value or "",
            f"[{c_color}]{change.classification}[/{c_color}]",
        )

    console.print(table)
