"""Nessie branch management CLI commands.

This module provides CLI commands for managing Nessie branches, including:
- Listing, creating, and deleting branches
- Merging branches with conflict detection
- Showing branch differences and diffs

The CLI uses pynessie client library when available and provides fallback
direct HTTP API calls for operations not supported by the client.

Example:
    $ phlo branch list
    $ phlo branch create feature/new-model --from main
    $ phlo branch merge feature/new-model main --dry-run
    $ phlo branch diff feature/new-model main

Commands:
    list: List all branches with optional tag inclusion.
    create: Create a new branch from an existing reference.
    delete: Delete a branch after confirmation (--yes to skip).
    merge: Merge source branch into target branch.
    diff: Show differences between two branches.

"""

import builtins
import json
from typing import Protocol
from urllib.parse import quote

import click
import requests
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.output import confirm_action, echo_json, service_unavailable_error, user_error
from phlo.logging import get_logger
from rich.console import Console
from rich.table import Table

from phlo_nessie.authorization import get_nessie_cli_adapter
from phlo_nessie.settings import get_settings as get_nessie_settings

console = Console()
logger = get_logger(__name__)


class _ReferenceLike(Protocol):
    """Structural type for pynessie references used by this CLI.

    Defines the minimal interface required for branch/tag references across
    different pynessie client versions; ``name`` is the branch or tag identifier.
    """

    name: str


def _list_references(client) -> list[_ReferenceLike]:
    """Return a reference list normalized across pynessie client versions.

    Handles API variations where references may be wrapped in a ``references```
    attribute or returned as a direct list.

    Example:
        >>> client = get_nessie_client()
        >>> refs = _list_references(client)
        >>> print([ref.name for ref in refs])
    """
    references = client.list_references()
    if hasattr(references, "references"):
        return builtins.list(references.references)
    return builtins.list(references)


def _ref_hash(ref: object) -> str | None:
    """Return the reference commit hash across pynessie model variants, or None.

    Handles attribute naming differences (``hash`` vs ``hash_``) across versions.

    Example:
        >>> ref = _list_references(client)[0]
        >>> hash = _ref_hash(ref)
        'abc123def...'
    """
    for attr_name in ("hash_", "hash"):
        ref_hash = getattr(ref, attr_name, None)
        if isinstance(ref_hash, str) and ref_hash:
            return ref_hash
    return None


def get_nessie_client():
    """Build a Nessie client from settings.

    Raises ClickException when pynessie is not installed or the connection to
    the configured Nessie URI fails.

    Example:
        >>> client = get_nessie_client()
        >>> refs = client.list_references()
    """
    logger.debug("nessie_branch_client_init_requested")
    try:
        from pynessie import init

        settings = get_nessie_settings()
        # init()'s first positional argument is a config directory, not a URL:
        # passing the address there silently fell back to localhost:19120.
        client = init(config_dict={"endpoint": settings.nessie_api_uri()})
        # pynessie's config only takes a boolean here, while requests also takes
        # the path of the stack's own CA.
        client._ssl_verify = settings.nessie_verify()
        logger.debug("nessie_branch_client_init_succeeded")
        return client
    except ImportError as e:
        logger.error("nessie_branch_client_dependency_missing", exc_info=True)
        raise click.ClickException(
            "pynessie not installed. Install with: pip install pynessie"
        ) from e
    except Exception as e:
        logger.error(
            "nessie_branch_client_init_failed",
            error=str(e),
            exc_info=True,
        )
        raise service_unavailable_error("Nessie") from e


@click.group()
def branch():
    """Manage Nessie branches for data versioning."""


@branch.command()
@click.option(
    "--all",
    is_flag=True,
    help="Include tags in addition to branches",
)
@click.option(
    "--json", "format", flag_value="json", default="table", help="Return a structured result."
)
def list(all: bool, format: str):
    """List all branches.

    Shows branch name, head commit hash, and default branch indicator.

    Examples:
        phlo branch list
        phlo branch list --all
        phlo branch list --json

    """
    logger.info(
        "nessie_branch_list_requested",
        include_tags=all,
        output_format=format,
    )
    try:
        client = get_nessie_client()

        refs = []

        for branch_ref in _list_references(client):
            ref_hash = _ref_hash(branch_ref)
            refs.append(
                {
                    "name": branch_ref.name,
                    "type": "branch",
                    "hash": ref_hash[:8] if ref_hash else "unknown",
                    "is_default": branch_ref.name == get_nessie_settings().nessie_default_ref,
                }
            )
        logger.info(
            "nessie_branch_list_refs_loaded",
            ref_count=len(refs),
        )

        if not refs:
            logger.info("nessie_branch_list_empty")
            if format == "json":
                click.echo("[]")
                return
            console.print("[yellow]No branches found[/yellow]")
            return

        if format == "json":
            logger.info(
                "nessie_branch_list_rendered",
                output_format=format,
                ref_count=len(refs),
            )
            click.echo(json.dumps(refs, indent=2))
        else:
            table = Table(title="Nessie Branches")
            table.add_column("Branch Name", style="cyan")
            table.add_column("Type", style="green")
            table.add_column("Head Hash", style="magenta")
            table.add_column("Default", justify="center")

            for ref in sorted(refs, key=lambda x: x["name"]):
                default_marker = "●" if ref["is_default"] else ""
                table.add_row(
                    str(ref["name"]),
                    str(ref["type"]),
                    str(ref["hash"]),
                    default_marker,
                )

            console.print(table)
            logger.info(
                "nessie_branch_list_rendered",
                output_format=format,
                ref_count=len(refs),
            )

    except click.ClickException:
        raise
    except Exception as e:
        logger.error(
            "nessie_branch_list_failed",
            include_tags=all,
            output_format=format,
            error=str(e),
            exc_info=True,
        )
        raise user_error("could not list Nessie branches", run="phlo services status") from e


@branch.command()
@click.argument("branch_name")
@click.option(
    "--from",
    "from_ref",
    default="main",
    help="Create branch from reference (default: main)",
)
@click.option("--json", "output_json", is_flag=True, help="Return a structured result.")
def create(branch_name: str, from_ref: str, output_json: bool):
    """Create a new branch.

    Creates branch from specified reference (default: main).

    Examples:
        phlo branch create feature/new-model
        phlo branch create feature/experiment --from dev

    """
    enforce_surface_mutation_authorization("branch.create", get_nessie_cli_adapter)
    logger.info(
        "nessie_branch_create_requested",
        branch_name=branch_name,
        from_ref=from_ref,
    )
    try:
        client = get_nessie_client()

        source_ref = None
        for ref in _list_references(client):
            if ref.name == from_ref:
                source_ref = ref
                break

        if not source_ref:
            logger.warning(
                "nessie_branch_create_source_not_found",
                branch_name=branch_name,
                from_ref=from_ref,
            )
            raise user_error(
                "reference not found",
                details={"Reference": from_ref},
                run="phlo branch list",
            )
        assert source_ref is not None

        try:
            new_branch = client.create_branch(
                branch=branch_name,
                ref=from_ref,
                hash_on_ref=_ref_hash(source_ref),
            )
            new_hash = _ref_hash(new_branch)
            if output_json:
                click.echo(json.dumps({"branch": branch_name, "from": from_ref, "head": new_hash}))
            else:
                console.print(f"[green]✓ Created branch: {branch_name}[/green]")
                console.print(f"  From: {from_ref}")
                console.print(f"  Head: {new_hash[:8] if new_hash else 'unknown'}")
            logger.info(
                "nessie_branch_create_succeeded",
                branch_name=branch_name,
                from_ref=from_ref,
                head=(new_hash[:8] if new_hash else "unknown"),
            )
        except Exception as e:
            if "already exists" in str(e).lower():
                logger.warning(
                    "nessie_branch_create_already_exists",
                    branch_name=branch_name,
                    from_ref=from_ref,
                )
                raise user_error(
                    "branch already exists",
                    details={"Branch": branch_name},
                    run="phlo branch list",
                ) from e
            logger.error(
                "nessie_branch_create_failed",
                branch_name=branch_name,
                from_ref=from_ref,
                error=str(e),
                exc_info=True,
            )
            raise user_error(
                "could not create branch",
                details={
                    "Branch": branch_name,
                    "From": from_ref,
                },
                run="phlo branch list",
            ) from e

    except click.ClickException:
        raise
    except Exception as e:
        logger.error(
            "nessie_branch_create_terminated",
            branch_name=branch_name,
            from_ref=from_ref,
            error=str(e),
            exc_info=True,
        )
        raise user_error(
            "could not create branch",
            details={
                "Branch": branch_name,
                "From": from_ref,
            },
            run="phlo services status",
        ) from e


@branch.command()
@click.argument("branch_name")
@click.option("--yes", "-y", is_flag=True, help="Do not ask for confirmation.")
@click.option("--json", "output_json", is_flag=True, help="Return a structured result.")
def delete(branch_name: str, yes: bool, output_json: bool):
    """Delete a branch, and every commit only it holds. Asks first.

    Examples:
        phlo branch delete feature/old-branch
        phlo branch delete feature/failed --yes

    """
    enforce_surface_mutation_authorization("branch.delete", get_nessie_cli_adapter)
    logger.info(
        "nessie_branch_delete_requested",
        branch_name=branch_name,
    )
    try:
        if branch_name == get_nessie_settings().nessie_default_ref:
            logger.warning(
                "nessie_branch_delete_default_forbidden",
                branch_name=branch_name,
            )
            raise user_error(
                "cannot delete the default branch",
                details={"Branch": branch_name},
            )

        client = get_nessie_client()

        branch_ref = None
        for ref in _list_references(client):
            if ref.name == branch_name:
                branch_ref = ref
                break

        if not branch_ref:
            logger.warning(
                "nessie_branch_delete_not_found",
                branch_name=branch_name,
            )
            raise user_error(
                "branch not found",
                details={"Branch": branch_name},
                run="phlo branch list",
            )
        assert branch_ref is not None

        try:
            branch_hash = _ref_hash(branch_ref)
            if not branch_hash:
                raise user_error(
                    "branch hash unavailable",
                    details={"Branch": branch_name},
                    run="phlo branch list",
                )
            click.echo(
                f"This deletes branch {branch_name} at commit {branch_hash[:12]}. "
                "Changes made only on it are lost.",
                err=True,
            )
            confirm_action(f"Delete branch {branch_name}?", yes=yes, abort=True)
            client.delete_branch(branch=branch_name, hash_=branch_hash)
            if output_json:
                click.echo(json.dumps({"deleted": branch_name, "head": branch_hash}))
            else:
                console.print(f"[green]✓ Deleted branch: {branch_name}[/green]")
            logger.info(
                "nessie_branch_delete_succeeded",
                branch_name=branch_name,
            )
        except (click.ClickException, click.Abort):
            raise
        except Exception as e:
            logger.error(
                "nessie_branch_delete_failed",
                branch_name=branch_name,
                error=str(e),
                exc_info=True,
            )
            raise user_error(
                "could not delete branch",
                details={"Branch": branch_name},
                run="phlo branch list",
            ) from e

    except (click.ClickException, click.Abort):
        raise
    except Exception as e:
        logger.error(
            "nessie_branch_delete_terminated",
            branch_name=branch_name,
            error=str(e),
            exc_info=True,
        )
        raise user_error(
            "could not delete branch",
            details={"Branch": branch_name},
            run="phlo services status",
        ) from e


def _authorize_merge(source_branch: str, dry_run: bool, no_delete_source: bool) -> None:
    """Authorize all intended mutations before contacting the catalog."""
    if not dry_run:
        enforce_surface_mutation_authorization("branch.merge", get_nessie_cli_adapter)
        if not no_delete_source:
            enforce_surface_mutation_authorization(
                "branch.delete", get_nessie_cli_adapter, resource_id=source_branch
            )


def _delete_merged_source(
    client, source_branch: str, target_branch: str, source_hash: str, quiet: bool = False
) -> bool:
    """Attempt source cleanup without turning a successful merge into a failure.

    Returns whether the source branch was deleted; ``quiet`` suppresses the console report.
    """
    try:
        client.delete_branch(branch=source_branch, hash_=source_hash)
        if not quiet:
            console.print(f"[green]✓ Deleted source branch: {source_branch}[/green]")
        logger.info(
            "nessie_branch_merge_source_deleted",
            source_branch=source_branch,
            target_branch=target_branch,
        )
        return True
    except Exception as e:
        logger.warning(
            "nessie_branch_merge_source_delete_failed",
            source_branch=source_branch,
            target_branch=target_branch,
            error=str(e),
            exc_info=True,
        )
        if not quiet:
            console.print(
                f"[yellow]Warning: Could not delete source branch {source_branch}[/yellow]"
            )
        return False


def _merge_hashes(client, source_branch: str, target_branch: str) -> tuple[str, str]:
    """Resolve both branches to their head hashes, or fail saying which is missing."""
    source_ref = None
    target_ref = None

    for ref in _list_references(client):
        if ref.name == source_branch:
            source_ref = ref
        if ref.name == target_branch:
            target_ref = ref

    if not source_ref:
        logger.warning(
            "nessie_branch_merge_source_not_found",
            source_branch=source_branch,
            target_branch=target_branch,
        )
        raise user_error(
            "source branch not found",
            details={"Branch": source_branch},
            run="phlo branch list",
        )
    assert source_ref is not None

    if not target_ref:
        logger.warning(
            "nessie_branch_merge_target_not_found",
            source_branch=source_branch,
            target_branch=target_branch,
        )
        raise user_error(
            "target branch not found",
            details={"Branch": target_branch},
            run="phlo branch list",
        )
    assert target_ref is not None

    source_hash = _ref_hash(source_ref)
    target_hash = _ref_hash(target_ref)
    if not source_hash or not target_hash:
        raise user_error(
            "branch hash unavailable",
            details={
                "Source": source_branch,
                "Target": target_branch,
            },
            run="phlo branch list",
        )

    return source_hash, target_hash


@branch.command()
@click.argument("source_branch")
@click.argument("target_branch", required=False, default="main")
@click.option(
    "--dry-run",
    is_flag=True,
    help="Preview merge without executing",
)
@click.option(
    "--no-delete-source",
    is_flag=True,
    help="Keep source branch after merge",
)
@click.option("--json", "output_json", is_flag=True, help="Return a structured result.")
def merge(
    source_branch: str,
    target_branch: str,
    dry_run: bool,
    no_delete_source: bool,
    output_json: bool = False,
):
    """Merge source branch into target branch.

    Detects conflicts and shows merge preview in dry-run mode.

    Examples:
        phlo branch merge feature/new-model main
        phlo branch merge feature/new-model main --dry-run
        phlo branch merge dev main --no-delete-source

    """
    # Merging deletes the source branch by default, so this also demands the
    # branch.delete permission unless --no-delete-source was passed. Dry-run
    # changes nothing and therefore skips authorization entirely.
    _authorize_merge(source_branch, dry_run, no_delete_source)
    logger.info(
        "nessie_branch_merge_requested",
        source_branch=source_branch,
        target_branch=target_branch,
        dry_run=dry_run,
        no_delete_source=no_delete_source,
    )
    try:
        client = get_nessie_client()

        source_hash, target_hash = _merge_hashes(client, source_branch, target_branch)

        if dry_run:
            differences = _fetch_branch_differences(source_branch, target_branch)
            logger.info(
                "nessie_branch_merge_dry_run",
                source_branch=source_branch,
                target_branch=target_branch,
                source_hash=source_hash[:8],
                target_hash=target_hash[:8],
            )
            if output_json:
                echo_json(
                    {
                        "source": source_branch,
                        "target": target_branch,
                        "source_hash": source_hash[:8],
                        "target_hash": target_hash[:8],
                        "dry_run": True,
                        "merged": False,
                        **differences,
                    }
                )
                return
            console.print(f"\n[bold]Dry-run: Merge {source_branch} into {target_branch}[/bold]")
            console.print(f"Source hash: {source_hash[:8]}")
            console.print(f"Target hash: {target_hash[:8]}")
            _render_differences(differences, "table")
            console.print("[yellow]No changes will be made (--dry-run)[/yellow]")
            return

        try:
            client.merge(
                from_ref=source_branch,
                onto_branch=target_branch,
                from_hash=source_hash,
                old_hash=target_hash,
            )
            if not output_json:
                console.print(f"[green]✓ Merged {source_branch} into {target_branch}[/green]")
            logger.info(
                "nessie_branch_merge_succeeded",
                source_branch=source_branch,
                target_branch=target_branch,
            )

            deleted = False
            if not no_delete_source:
                deleted = _delete_merged_source(
                    client, source_branch, target_branch, source_hash, quiet=output_json
                )
            if output_json:
                echo_json(
                    {
                        "source": source_branch,
                        "target": target_branch,
                        "dry_run": False,
                        "merged": True,
                        "source_deleted": deleted,
                    }
                )

        except click.ClickException:
            raise
        except Exception as e:
            error_msg = str(e).lower()
            if "conflict" in error_msg:
                logger.warning(
                    "nessie_branch_merge_conflict",
                    source_branch=source_branch,
                    target_branch=target_branch,
                    error=str(e),
                    exc_info=True,
                )
                raise user_error(
                    "merge conflict detected",
                    details={
                        "Source": source_branch,
                        "Target": target_branch,
                    },
                    run=f"phlo branch diff {source_branch} {target_branch}",
                ) from e
            logger.error(
                "nessie_branch_merge_failed",
                source_branch=source_branch,
                target_branch=target_branch,
                error=str(e),
                exc_info=True,
            )
            raise user_error(
                "could not merge branches",
                details={
                    "Source": source_branch,
                    "Target": target_branch,
                },
                run=f"phlo branch diff {source_branch} {target_branch}",
            ) from e

    except click.ClickException:
        raise
    except Exception as e:
        logger.error(
            "nessie_branch_merge_terminated",
            source_branch=source_branch,
            target_branch=target_branch,
            dry_run=dry_run,
            no_delete_source=no_delete_source,
            error=str(e),
            exc_info=True,
        )
        raise user_error(
            "could not merge branches",
            details={
                "Source": source_branch,
                "Target": target_branch,
            },
            run="phlo services status",
        ) from e


def _require_branches(client, source_branch: str, target_branch: str) -> None:
    """Raise a user error unless both branches exist."""
    names = {ref.name for ref in _list_references(client)}
    if source_branch in names and target_branch in names:
        return
    logger.warning(
        "nessie_branch_diff_refs_not_found",
        source_branch=source_branch,
        target_branch=target_branch,
    )
    raise user_error(
        "one or both branches were not found",
        details={
            "Source": source_branch,
            "Target": target_branch,
        },
        run="phlo branch list",
    )


def _classify_diff_entries(entries: builtins.list[dict]) -> dict[str, builtins.list[str]]:
    """Group Nessie diff entries by how the source differs from the target.

    ``from`` is the source branch's side of an entry and ``to`` the target's;
    Nessie sends the missing side as null. Namespaces are not tables, and
    entries with neither side say nothing, so both are ignored.
    """
    differences: dict[str, builtins.list[str]] = {
        "added_tables": [],
        "modified_tables": [],
        "deleted_tables": [],
    }
    for entry in entries:
        source, target = entry.get("from"), entry.get("to")
        content = source if source is not None else target
        if content is None or content.get("type") == "NAMESPACE":
            continue
        if target is None:
            category = "added_tables"
        elif source is None:
            category = "deleted_tables"
        else:
            category = "modified_tables"
        differences[category].append(".".join(entry.get("key", {}).get("elements", [])))
    return differences


def _fetch_branch_differences(
    source_branch: str, target_branch: str
) -> dict[str, builtins.list[str]]:
    """Fetch every table difference from the Nessie diff API, page by page."""
    settings = get_nessie_settings()
    # Branch names such as feature/new-model must stay one path segment.
    diff_url = (
        f"{settings.nessie_scheme()}://{settings.nessie_host}:{settings.nessie_port}"
        f"/api/v2/trees/{quote(source_branch, safe='')}/diff/{quote(target_branch, safe='')}"
    )
    entries: builtins.list[dict] = []
    params: dict[str, str] = {}
    while True:
        resp = requests.get(diff_url, params=params, timeout=10, verify=settings.nessie_verify())
        resp.raise_for_status()
        page = resp.json()
        entries.extend(page.get("diffs", []))
        if not page.get("hasMore") or not page.get("token"):
            return _classify_diff_entries(entries)
        params = {"page-token": page["token"]}


def _render_differences(differences: dict[str, builtins.list[str]], format: str) -> None:
    """Print differences as JSON or as a table, noting when there are none."""
    if format == "json":
        click.echo(json.dumps(differences, indent=2))
        return
    if not any(differences.values()):
        console.print("[yellow]No differences found[/yellow]")
        return
    table = Table(title="Branch Differences")
    table.add_column("Type", style="cyan")
    table.add_column("Table Name", style="green")
    for diff_type, tables in differences.items():
        for table_name in tables:
            table.add_row(diff_type.replace("_", " ").title(), table_name)
    console.print(table)


@branch.command()
@click.argument("source_branch")
@click.argument("target_branch", required=False, default="main")
@click.option(
    "--json", "format", flag_value="json", default="table", help="Return a structured result."
)
def diff(source_branch: str, target_branch: str, format: str):
    """Show differences between branches.

    Added tables exist only on the source, deleted tables only on the target,
    and modified tables differ between the two.

    Examples:
        phlo branch diff feature/new-model main
        phlo branch diff dev main --json

    """
    logger.info(
        "nessie_branch_diff_requested",
        source_branch=source_branch,
        target_branch=target_branch,
        output_format=format,
    )
    try:
        _require_branches(get_nessie_client(), source_branch, target_branch)

        if format != "json":
            console.print(f"\n[bold]Differences: {source_branch} -> {target_branch}[/bold]")

        differences = _fetch_branch_differences(source_branch, target_branch)
        _render_differences(differences, format)
        logger.info(
            "nessie_branch_diff_rendered",
            source_branch=source_branch,
            target_branch=target_branch,
            output_format=format,
            added_count=len(differences["added_tables"]),
            modified_count=len(differences["modified_tables"]),
            deleted_count=len(differences["deleted_tables"]),
        )

    except click.ClickException:
        raise
    except Exception as e:
        logger.error(
            "nessie_branch_diff_failed",
            source_branch=source_branch,
            target_branch=target_branch,
            output_format=format,
            error=str(e),
            exc_info=True,
        )
        raise user_error(
            "could not compare branches",
            details={
                "Source": source_branch,
                "Target": target_branch,
            },
            run="phlo branch list",
        ) from e
