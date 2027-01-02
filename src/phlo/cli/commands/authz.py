"""CLI commands for RBAC authorization management.

Exposes the validate/plan/sync/verify pipeline over RBACConfigLoader and
SyncController. A real sync is gated by require_mutation_authorization;
read-only commands run unauthenticated.

Imported by phlo.cli.main to expose the `phlo authz` command group; covered by tests/cli.
Drives phlo.rbac sync over phlo.application.discovery with mutation authorization wrappers.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from contextlib import chdir, suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any, NoReturn

import click

from phlo.application.access_policies import (
    check_access_policies,
    overtaken_copies,
    plan_access_change,
)
from phlo.application.discovery import discover_capabilities
from phlo.application.live_policies import tell_services
from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.personal_data import personal_data
from phlo.cli.output import echo_json, json_option, user_error
from phlo.config.project import as_current_format
from phlo.logging import get_logger
from phlo.rbac.config import RBACConfigLoader
from phlo.rbac.files import AccessPlan, AccessRefused, write_access
from phlo.rbac.registry import COMPILER_REGISTRY
from phlo.rbac.show import Answer, answer, show_hidden, show_labels
from phlo.rbac.statements import (
    AccessChange,
    Mask,
    SetLabel,
    SettingsStatement,
    Show,
    StatementInvalid,
    UseRole,
    read_statements,
)
from phlo.rbac.sync import SyncController
from phlo.security.policies_now import project_labels, project_policies, settings_now

logger = get_logger(__name__)

_NOT_TRIED = "This command does not look whether the table has such a column. The Query page does that first."

_ENGINE_TOLD = (
    "✓ The query engine has the rules about tables and hidden columns, for everyone who signs "
    "in to it."
)
_NOBODY_KEEPS_RULES = (
    "No service of this project keeps rules of its own, so there is nothing to copy. "
    "Observatory and the API read access/ themselves."
)


def _failed(message: str) -> NoReturn:
    raise user_error(message, reason_code="authz_failed")


def _ensure_capabilities_discovered() -> None:
    """Ensure capabilities are discovered before executing authz commands."""
    with suppress(Exception):
        discover_capabilities()


@click.group(name="authz")
def authz_group():
    """Say who may do what, and pass it on to the engines that keep to it."""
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
def access_sql(  # reason: one parameter per option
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
    if from_stdin and statements:
        raise click.UsageError("Give the statements or --stdin, not both.")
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
            if shows[0].what == "labels":
                _show_labels(root, shows[0], output_json)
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
        if any(map(_names_a_column, changes)):
            plan.notes.append(_NOT_TRIED)
        before = settings_now(root)
        if not check_only:
            write_access(root, plan)
        # An engine that people sign in to themselves goes by their roles too.
        after = before if plan.settings is None else plan.settings
        plan.notes.extend(_tell_engines(root, before, after, check_only=check_only))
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
    _say_plan(plan, check_only=check_only)


def _names_a_column(change: AccessChange) -> bool:
    return bool(
        (isinstance(change, Mask) and change.instead)
        or (isinstance(change, SetLabel) and change.so)
    )


def _show_labels(root: Path, asked: Show, output_json: bool) -> None:
    followed = project_labels(root)
    shown = show_labels(followed, project_policies(root), asked.tables)
    if output_json:
        echo_json(
            {
                "columns": list(shown.columns),
                "rows": shown.rows,
                "not_followed": [asdict(one) for one in followed.unsure],
            }
        )
        return
    _print_answer(shown, output_json)
    for one in followed.unsure:
        show.warning(one.said)


def _say_plan(plan: Any, *, check_only: bool) -> None:
    if check_only and plan.files:
        changed = " and ".join(change.path for change in plan.files)
        show.heading(f"This would change {changed}", "nothing has changed yet")
    for line in plan.did:
        show.line(line, symbol="·" if check_only else "✓")
    for line in plan.notes:
        show.line(line)


def _tell_engines(
    root: Path, before: Mapping[str, Any], settings: dict[str, Any], *, check_only: bool
) -> list[str]:
    """Write what query engines read from files of their own; say what is left to do."""
    change = tell_services(root, before, as_current_format(settings), check_only=check_only)
    if change is None:
        return []
    generated = root / ".phlo"
    used = [name for name in change.restart if (generated / name).is_dir()]
    if not used:
        return [*change.notes]
    return [
        *change.notes,
        "Run phlo services restart"
        + "".join(f" --service {name}" for name in used)
        + " once: until then, programs that ask it themselves see everything.",
    ]


def _tell_engines_again(root: Path) -> bool:
    """Write what query engines read, after someone edited the files. Whether any reads some."""
    settings = settings_now(root)
    change = tell_services(root, settings, settings)
    return change is not None and any(change.files.values())


def _print_answer(shown: Answer, output_json: bool) -> None:
    if output_json:
        echo_json({"columns": list(shown.columns), "rows": shown.rows})
        return
    show.table(
        shown.columns,
        [[_cell(row[key]) for key in shown.columns] for row in shown.rows],
        empty="There are none.",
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
        show.warning(f"The files are written but not committed: {exc.message}")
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
        show.done("The access rules are valid")
        sys.exit(0)
    show.failed("The access rules are not valid", {"Problems": "\n".join(errors)})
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
    type=click.Choice(sorted(COMPILER_REGISTRY)),
    help="Specific backends to plan for (default: all).",
)
@json_option
def plan(path, backend, output_json):
    """Create a sync plan without applying changes.

    This shows what changes would be made to each backend without actually
    making them. Use this to review changes before applying.

    Exit code 0 means planning succeeded. Non-zero means errors occurred.
    """

    loader = RBACConfigLoader(path)
    controller = SyncController(loader=loader)

    backends = list(backend) if backend else None

    try:
        with chdir(path or Path.cwd()):
            plans = controller.plan(backends=backends)
    except Exception as e:
        _failed(f"Planning failed: {e}")
    exit_code = 1 if any(item.errors for item in plans.values()) else 0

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
                        "notes": list(item.notes),
                    }
                    for name, item in plans.items()
                }
            }
        )
        sys.exit(exit_code)

    if not plans:
        show.line(_NOBODY_KEEPS_RULES)
        sys.exit(0)

    for backend_name, plan in plans.items():
        show.heading(backend_name, show.count(len(plan.changes), "change"))
        show.table(
            ["Change", "Rule", "Statement"],
            [
                [
                    change.change_type,
                    change.artifact.name,
                    " ".join(change.artifact.statement[:80].split()) + "...",
                ]
                for change in plan.changes
            ],
        )
        show.facts(
            {
                "Notes": "\n".join(plan.notes) or None,
                "Errors": "\n".join(plan.errors) or None,
                "Version": plan.version_hash,
            }
        )
        show.line()
    sys.exit(exit_code)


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
    type=click.Choice(sorted(COMPILER_REGISTRY)),
    help="Specific backends to sync (default: all).",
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
def sync(path, backend, dry_run, output_json):
    """Synchronize RBAC policies to backend-native enforcement.

    This compiles canonical RBAC policies into backend-specific artifacts
    and applies them to the target backends (PostgreSQL, MinIO, Nessie). Query engines
    that people sign in to themselves get the rules about tables and hidden columns too.

    Exit code 0 means sync succeeded. Non-zero means failures occurred.
    """

    loader = RBACConfigLoader(path)
    controller = SyncController(loader=loader)

    backends = list(backend) if backend else None

    try:
        with chdir(path or Path.cwd()):
            results = controller.sync(backends=backends, dry_run=dry_run)
            told = not dry_run and backends is None and _tell_engines_again(Path.cwd())
            older = overtaken_copies(Path.cwd(), settings_now(Path.cwd()))
    except Exception as e:
        _failed(f"Sync failed: {e}")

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
                        "errors": list(item.errors or []),
                        "notes": list(item.notes),
                    }
                    for name, item in results.items()
                },
                "copies_to_make_again": older,
            }
        )
        sys.exit(0 if all(item.success for item in results.values()) else 1)

    if told:
        show.line(_ENGINE_TOLD)
    for said in older:
        show.warning(said)
    if not results:
        if not told:
            show.line(_NOBODY_KEEPS_RULES)
        sys.exit(0)

    has_failures = False

    for backend_name, result in results.items():
        show.answer(
            "✓" if result.success else "✗",
            f"{backend_name}: {show.count(result.applied_count, 'rule')} applied",
            {
                "Failed": result.failed_count or None,
                "Errors": "\n".join(result.errors) or None,
                "Notes": "\n".join(result.notes) or None,
                "Version": result.version_hash,
            },
        )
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
            "notes": list(item.notes),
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
    type=click.Choice(sorted(COMPILER_REGISTRY)),
    help="Specific backends to verify (default: all).",
)
@json_option
def verify(path, backend, output_json):
    """Verify backend state matches desired RBAC state.

    Compares the current state of each backend against the desired state
    defined in canonical RBAC configuration. Reports any drift.

    Exit code 0 means backends are in sync. Non-zero means drift detected.
    """

    loader = RBACConfigLoader(path)
    controller = SyncController(loader=loader)

    backends = list(backend) if backend else None

    try:
        with chdir(path or Path.cwd()):
            results = controller.verify(backends=backends)
    except Exception as e:
        _failed(f"Verification failed: {e}")

    if output_json:
        result = _verify_result(results)
        echo_json(result)
        sys.exit(1 if result.get("errors") else 0)

    if not results:
        show.line(_NOBODY_KEEPS_RULES)
        sys.exit(0)

    has_drift = False

    for backend_name, result in results.items():
        drift = {"Missing": result.missing, "Extra": result.extra, "Different": result.mismatched}
        same = result.in_sync and not any(drift.values())
        show.answer(
            "✓" if same else "✗",
            f"{backend_name} {'has the same rules' if same else 'has other rules'}",
            [
                ("Error", result.error or None),
                *(
                    (kind, "\n".join(artifact.name for artifact in artifacts) or None)
                    for kind, artifacts in drift.items()
                ),
                ("Notes", "\n".join(result.notes) or None),
            ],
            next=[] if same else [("phlo authz sync", "copy the project's rules to it")],
        )
        has_drift = has_drift or not result.in_sync or any(drift.values())

    sys.exit(1 if has_drift else 0)
