"""CLI commands for RBAC authorization management.

Exposes the validate/plan/sync/verify/revert workflow over RBACConfigLoader
and SyncController. Mutating commands (real sync, any revert) are gated by
require_mutation_authorization; read-only commands run unauthenticated.

Imported by phlo.cli.main to expose the `phlo authz` command group; covered by tests/cli.
Drives phlo.rbac sync over phlo.application.discovery with mutation authorization wrappers.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any

import click

from phlo.application.access_policies import (
    change_while_running,
    check_access_policies,
    plan_access_change,
)
from phlo.application.discovery import discover_capabilities
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.personal_data import personal_data
from phlo.cli.output import echo_json, json_option, user_error
from phlo.config.project import as_current_format
from phlo.logging import get_logger
from phlo.rbac.config import RBACConfigLoader
from phlo.rbac.files import AccessPlan, AccessRefused, write_access
from phlo.rbac.show import Answer, answer, show_hidden
from phlo.rbac.statements import (
    Mask,
    SettingsStatement,
    Show,
    StatementInvalid,
    UseRole,
    read_statements,
)
from phlo.rbac.sync import SyncController
from phlo.security.policies_now import project_policies, settings_now

logger = get_logger(__name__)

_NOT_TRIED = "This command does not look whether the table has such a column. The Query page does that first."


def _failed(message: str, output_json: bool) -> None:
    """Report a failure: a structured error with --json, the plain message otherwise."""
    if output_json:
        raise user_error(message, reason_code="authz_failed")
    click.echo(message, err=True)
    sys.exit(1)


def _ensure_capabilities_discovered() -> None:
    """Ensure capabilities are discovered before executing authz commands."""
    with suppress(Exception):
        discover_capabilities()


@click.group(name="authz")
def authz_group():
    """Manage RBAC authorization policies and backend synchronization.

    This command group provides tools for:
    - Validating RBAC configuration
    - Planning and applying policy changes to backends
    - Verifying backend state matches desired state
    - Reverting applied changes

    For more information, see Spec 0017: RBAC Core Services Enforcement.
    """
    _ensure_capabilities_discovered()


authz_group.add_command(personal_data)


@authz_group.command("sql")
@click.argument("statements", required=False)
@click.option("--stdin", "from_stdin", is_flag=True, help="Read the statements from standard input")
@click.option(
    "--check", "check_only", is_flag=True, help="Say what would change, and change nothing"
)
@click.option("--by", help="Who asked for it, for the commit")
@click.option("--why", help="The reason, for the commit")
@json_option
@require_mutation_authorization("authz.sql", when=lambda given: not given["check_only"])
def access_sql(  # noqa: PLR0913 # reason: one parameter per option
    statements: str | None,
    from_stdin: bool,
    check_only: bool,
    by: str | None,
    why: str | None,
    output_json: bool,
) -> None:
    """Change or show who may do what, with the SQL that Observatory takes too.

    It changes access/roles.yaml, access/policies.yaml and, for what is hidden
    from someone, access/tables/. phlo uses the new rules right away.

    Examples:
        phlo authz sql "CREATE ROLE finance; GRANT SELECT ON SCHEMA gold TO ROLE finance"
        phlo authz sql "GRANT ROLE finance TO USER anna@example.com"
        phlo authz sql "ALTER TABLE gold.customers ALTER COLUMN email SET MASK '***' EXCEPT ROLE finance"
        phlo authz sql "SHOW USERS"
    """
    sql = sys.stdin.read() if from_stdin else statements
    if not sql:
        raise click.UsageError("Give the statements, or --stdin to read them.")
    root = Path.cwd()
    try:
        asked = read_statements(sql)
        if any(isinstance(one, SettingsStatement) for one in asked):
            raise StatementInvalid("For settings, run phlo settings list or phlo settings set.")
        shows = [one for one in asked if isinstance(one, Show)]
        if shows:
            if len(asked) > 1:
                raise StatementInvalid("Run SHOW by itself.")
            if shows[0].what == "personal":
                about = shows[0].tables.pattern if shows[0].tables else "*"
                click.get_current_context().invoke(
                    personal_data,
                    tables=() if about == "*" else (about,),
                    output_json=output_json,
                )
                return
            shown = (
                show_hidden(project_policies(root), shows[0].tables)
                if shows[0].what == "masks"
                else answer(RBACConfigLoader(root).load(), shows[0])
            )
            _print_answer(shown, output_json)
            return
        changes = [one for one in asked if not isinstance(one, Show | UseRole | SettingsStatement)]
        if len(changes) < len(asked):
            raise StatementInvalid("USE ROLE is for the Query page and notebooks.")
        plan = plan_access_change(root, changes)
        if any(isinstance(one, Mask) and one.instead for one in changes):
            plan.notes.append(_NOT_TRIED)
        before = settings_now(root)
        if not check_only:
            write_access(root, plan)
        if plan.settings is not None:
            plan.notes.extend(_tell_engines(root, before, plan.settings, check_only=check_only))
    except (AccessRefused, StatementInvalid, FileNotFoundError, ValueError) as exc:
        raise user_error(str(exc)) from exc
    commit = None if check_only else _commit_access(root, plan, sql, by=by, why=why)
    if output_json:
        echo_json(
            {
                "did": plan.did,
                "notes": plan.notes,
                "newly_listed": plan.newly_listed,
                "files": [asdict(change) for change in plan.files],
                "commit": commit,
            }
        )
        return
    if check_only and plan.files:
        changed = " and ".join(change.path for change in plan.files)
        click.echo(f"This would change {changed}. Nothing has changed yet. Afterwards:")
    for line in [*plan.did, *plan.notes]:
        click.echo(line)


def _tell_engines(
    root: Path, before: Mapping[str, Any], settings: dict[str, Any], *, check_only: bool
) -> list[str]:
    """Write what query engines read from files of their own; say what is left to do."""
    from phlo.cli.commands.services.utils import (
        _get_service_overrides,
        _record_regenerated_files,
    )
    from phlo.plugins.compose.service_files import write_live

    generated = root / ".phlo"
    if not generated.is_dir():
        return []
    after = as_current_format(settings)
    change = change_while_running(before, after)
    if not check_only:
        written = write_live(generated, change.files, _get_service_overrides(after))
        _record_regenerated_files(generated, written)
    used = [name for name in change.restart if (generated / name).is_dir()]
    if not used:
        return [*change.notes]
    return [
        *change.notes,
        "Run phlo services restart"
        + "".join(f" --service {name}" for name in used)
        + " once: until then, programs that ask it themselves see everything.",
    ]


def _print_answer(shown: Answer, output_json: bool) -> None:
    if output_json:
        echo_json({"columns": list(shown.columns), "rows": shown.rows})
        return
    if not shown.rows:
        click.echo("Nothing.")
        return
    table = [
        shown.columns,
        *(tuple(_cell(row[key]) for key in shown.columns) for row in shown.rows),
    ]
    widths = [max(len(row[at]) for row in table) for at in range(len(shown.columns))]
    for row in table:
        click.echo(
            "  ".join(text.ljust(width) for text, width in zip(row, widths, strict=True)).rstrip()
        )


def _cell(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "" if value is None else str(value)


def _commit_access(
    root: Path, plan: AccessPlan, sql: str, *, by: str | None, why: str | None
) -> str | None:
    """Commit the access files, in a project that keeps its changes in Git."""
    from phlo.changes.live import commit
    from phlo.config.project import load_project_model
    from phlo.exceptions import PhloConfigError

    if not plan.files or not load_project_model(root).changes.commit:
        return None
    message = "\n\n".join(
        part
        for part in (f"access: {plan.did[0]}", sql.strip(), why, f"Changed by {by}" if by else None)
        if part
    )
    try:
        return commit(root, [change.path for change in plan.files], message)
    except PhloConfigError as exc:
        click.echo(f"Warning: the files are written but not committed: {exc.message}", err=True)
        return None


@authz_group.command()
@click.option(
    "--path",
    type=click.Path(exists=True, file_okay=False, dir_okay=True, path_type=Path),
    default=None,
    help="The project whose access/ folder has the roles and policies (default: this folder).",
)
@json_option
def validate(path, output_json):
    """Validate RBAC configuration files.

    Checks that roles.yaml and policies.yaml are valid and consistent.
    This includes:
    - Valid YAML syntax
    - Role hierarchy has no cycles
    - All referenced roles exist
    - Policy rules are well-formed
    - The query engine can enforce what access_policies hide

    Exit code 0 means validation passed. Non-zero means errors were found.
    """

    loader = RBACConfigLoader(path)
    is_valid, errors = loader.validate()
    # The query engine has a say too: what it cannot enforce makes it refuse every query.
    try:
        check_access_policies(settings_now(path))
    except ValueError as exc:
        is_valid, errors = False, [*errors, str(exc)]

    if output_json:
        echo_json({"valid": is_valid, "errors": list(errors)})
        sys.exit(0 if is_valid else 1)

    if is_valid:
        click.echo("Validation passed.")
        sys.exit(0)
    else:
        click.echo("Validation failed:", err=True)
        for error in errors:
            click.echo(f"  - {error}", err=True)
        sys.exit(1)


@authz_group.command()
@click.option(
    "--path",
    type=click.Path(exists=True, file_okay=False, dir_okay=True, path_type=Path),
    default=None,
    help="The project whose access/ folder has the roles and policies (default: this folder).",
)
@click.option(
    "--backend",
    multiple=True,
    help="Specific backends to plan for (default: all).",
)
@click.option(
    "--environment",
    default="development",
    help="Environment name (development, staging, production).",
)
@json_option
def plan(path, backend, environment, output_json):
    """Create a sync plan without applying changes.

    This shows what changes would be made to each backend without actually
    making them. Use this to review changes before applying.

    Exit code 0 means planning succeeded. Non-zero means errors occurred.
    """

    loader = RBACConfigLoader(path)
    controller = SyncController(loader=loader)

    backends = list(backend) if backend else None

    try:
        plans = controller.plan(backends=backends, environment=environment)
    except Exception as e:
        _failed(f"Planning failed: {e}", output_json)

    if output_json:
        echo_json(
            {
                "backends": {
                    name: {
                        "version_hash": item.version_hash,
                        "changes": [
                            {
                                "type": str(change.change_type),
                                "artifact": change.artifact.name,
                                "statement": change.artifact.statement,
                            }
                            for change in item.changes
                        ],
                        "errors": list(item.errors or []),
                    }
                    for name, item in plans.items()
                }
            }
        )
        sys.exit(0)

    if not plans:
        click.echo("No plans generated.")
        sys.exit(0)

    for backend_name, plan in plans.items():
        click.echo(f"\n=== {backend_name} ===")
        click.echo(f"Version hash: {plan.version_hash}")
        click.echo(f"Changes: {len(plan.changes)}")

        if plan.changes:
            click.echo("\nPlanned changes:")
            for change in plan.changes:
                click.echo(f"  [{change.change_type}] {change.artifact.name}")
                click.echo(f"    Statement: {change.artifact.statement[:80]}...")

        if plan.errors:
            click.echo("\nErrors:")
            for error in plan.errors:
                click.echo(f"  - {error}")

    sys.exit(0)


@authz_group.command()
@click.option(
    "--path",
    type=click.Path(exists=True, file_okay=False, dir_okay=True, path_type=Path),
    default=None,
    help="The project whose access/ folder has the roles and policies (default: this folder).",
)
@click.option(
    "--backend",
    multiple=True,
    help="Specific backends to sync (default: all).",
)
@click.option(
    "--environment",
    default="development",
    help="Environment name (development, staging, production).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Plan changes without applying them.",
)
@json_option
# Dry-run applies nothing, so it is exempt from mutation authorization;
# only a real sync requires it.
@require_mutation_authorization("authz.sync", when=lambda params: not params.get("dry_run"))
def sync(path, backend, environment, dry_run, output_json):
    """Synchronize RBAC policies to backend-native enforcement.

    This compiles canonical RBAC policies into backend-specific artifacts
    and applies them to the target backends (Trino, PostgreSQL, Hasura, etc.).

    Exit code 0 means sync succeeded. Non-zero means failures occurred.
    """

    loader = RBACConfigLoader(path)
    controller = SyncController(loader=loader)

    backends = list(backend) if backend else None

    try:
        results = controller.sync(
            backends=backends,
            environment=environment,
            dry_run=dry_run,
        )
    except Exception as e:
        _failed(f"Sync failed: {e}", output_json)

    if output_json:
        echo_json(
            {
                "dry_run": bool(dry_run),
                "backends": {
                    name: {
                        "version_hash": item.version_hash,
                        "success": item.success,
                        "applied": item.applied_count,
                        "failed": item.failed_count,
                        "revert_ids": list(item.revert_ids),
                        "errors": list(item.errors or []),
                    }
                    for name, item in results.items()
                },
            }
        )
        sys.exit(0 if all(item.success for item in results.values()) else 1)

    if not results:
        click.echo("No sync results.")
        sys.exit(0)

    has_failures = False

    for backend_name, result in results.items():
        click.echo(f"\n=== {backend_name} ===")
        click.echo(f"Version hash: {result.version_hash}")
        click.echo(f"Success: {result.success}")
        click.echo(f"Applied: {result.applied_count}")
        click.echo(f"Failed: {result.failed_count}")
        if result.revert_ids:
            click.echo(f"To undo: phlo authz revert {' '.join(result.revert_ids)}")

        if result.errors:
            click.echo("\nErrors:")
            for error in result.errors:
                click.echo(f"  - {error}")

        if not result.success:
            has_failures = True

    if has_failures:
        sys.exit(1)
    sys.exit(0)


def _verify_result(results: dict) -> dict:
    """The structured verification result; ``errors`` names the backends that drifted."""
    report = {
        name: {
            "in_sync": item.in_sync,
            "error": item.error,
            "missing": [a.name for a in item.missing or []],
            "extra": [a.name for a in item.extra or []],
            "mismatched": [a.name for a in item.mismatched or []],
        }
        for name, item in results.items()
    }
    drifted = sorted(
        name
        for name, item in report.items()
        if not item["in_sync"] or item["missing"] or item["extra"] or item["mismatched"]
    )
    result: dict = {"backends": report}
    if drifted:
        result["errors"] = [f"Drift found in: {', '.join(drifted)}"]
    return result


@authz_group.command()
@click.option(
    "--path",
    type=click.Path(exists=True, file_okay=False, dir_okay=True, path_type=Path),
    default=None,
    help="The project whose access/ folder has the roles and policies (default: this folder).",
)
@click.option(
    "--backend",
    multiple=True,
    help="Specific backends to verify (default: all).",
)
@click.option(
    "--environment",
    default="development",
    help="Environment name (development, staging, production).",
)
@json_option
def verify(path, backend, environment, output_json):
    """Verify backend state matches desired RBAC state.

    Compares the current state of each backend against the desired state
    defined in canonical RBAC configuration. Reports any drift.

    Exit code 0 means backends are in sync. Non-zero means drift detected.
    """

    loader = RBACConfigLoader(path)
    controller = SyncController(loader=loader)

    backends = list(backend) if backend else None

    try:
        results = controller.verify(backends=backends, environment=environment)
    except Exception as e:
        _failed(f"Verification failed: {e}", output_json)

    if not results:
        _failed("No verification results — nothing was verified.", output_json)

    if output_json:
        result = _verify_result(results)
        echo_json(result)
        sys.exit(1 if result.get("errors") else 0)

    has_drift = False

    for backend_name, result in results.items():
        click.echo(f"\n=== {backend_name} ===")
        click.echo(f"In sync: {result.in_sync}")

        if not result.in_sync:
            has_drift = True

        if result.error:
            click.echo(f"Error: {result.error}")

        if result.missing:
            click.echo(f"\nMissing artifacts: {len(result.missing)}")
            for artifact in result.missing:
                click.echo(f"  - {artifact.name}")
            has_drift = True

        if result.extra:
            click.echo(f"\nExtra artifacts: {len(result.extra)}")
            for artifact in result.extra:
                click.echo(f"  - {artifact.name}")
            has_drift = True

        if result.mismatched:
            click.echo(f"\nMismatched artifacts: {len(result.mismatched)}")
            for artifact in result.mismatched:
                click.echo(f"  - {artifact.name}")
            has_drift = True

    if has_drift:
        sys.exit(1)
    sys.exit(0)


@authz_group.command()
@click.argument("revert_ids", nargs=-1, required=True)
@click.option(
    "--path",
    type=click.Path(exists=True, file_okay=False, dir_okay=True, path_type=Path),
    default=None,
    help="The project whose access/ folder has the roles and policies (default: this folder).",
)
@click.option(
    "--backend",
    multiple=True,
    help="Specific backends to revert (default: all).",
)
@click.option(
    "--environment",
    default="development",
    help="Environment name (development, staging, production).",
)
@json_option
@require_mutation_authorization("authz.revert")
def revert(path, revert_ids, backend, environment, output_json):
    """Revert previously applied policy changes.

    Takes the IDs that phlo authz sync printed, and removes what that sync
    added to each service. The next sync adds it again, unless you also
    change the roles or policies in access/.

    Exit code 0 means revert succeeded. Non-zero means failures occurred.
    """

    loader = RBACConfigLoader(path)
    controller = SyncController(loader=loader)

    backends = list(backend) if backend else None

    try:
        results = controller.revert(
            revert_ids=list(revert_ids),
            backends=backends,
            environment=environment,
        )
    except Exception as e:
        _failed(f"Revert failed: {e}", output_json)

    if output_json:
        echo_json(
            {
                "backends": {
                    name: {"reverted": len(ids), "errors": list(errors)}
                    for name, (ids, errors) in results.items()
                }
            }
        )
        sys.exit(1 if any(errors for _, errors in results.values()) else 0)

    has_failures = False

    for backend_name, (success_ids, errors) in results.items():
        click.echo(f"\n=== {backend_name} ===")
        click.echo(f"Reverted: {len(success_ids)}")
        click.echo(f"Errors: {len(errors)}")

        if errors:
            click.echo("\nErrors:")
            for error in errors:
                click.echo(f"  - {error}")
            has_failures = True

    if has_failures:
        sys.exit(1)
    sys.exit(0)
