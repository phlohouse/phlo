"""Materialize command for Dagster assets via the configured container backend.

This module implements the `phlo materialize` CLI command, providing a
convenient interface for materializing Dagster assets through Docker or
Podman container execution. It handles environment setup and passes
through to Dagster's asset materialization CLI.

Features:
    - Single asset or asset selection expression materialization
    - Partition support for time-sliced assets
    - Schema contract refresh control
    - Dry-run mode for command preview
    - Platform-aware environment injection (PHLO_HOST_PLATFORM)
    - Automatic Dagster container discovery
    - Streaming output from container execution

Environment Variables:
    - PHLO_HOST_PLATFORM: Host OS platform for DuckDB compatibility
    - PHLO_PROJECT_PATH: Project path within container
    - PHLO_AUTO_REFRESH_CONTRACTS: Enable schema contract refresh
    - PHLO_CONTRACT_REFRESH_SELECTION: Assets to refresh contracts for

Container Integration:
    The command uses the selected project container backend to run Dagster
CLI commands within the running Dagster container. This ensures:
    - Access to configured resources (Trino, MinIO, etc.)
    - Consistent Python environment
    - Proper logging context

Example:
    CLI usage::

        phlo materialize dlt_orders
        phlo materialize dlt_orders --partition 2025-01-15
        phlo materialize --select "tag:bronze"
        phlo materialize dlt_orders --dry-run
        phlo materialize dlt_orders --no-contract-refresh

"""

from __future__ import annotations

import asyncio
import re
import subprocess
import sys
import time
import uuid
from collections import deque
from time import sleep as _sleep
from typing import Optional

import click
from phlo.application.discovery import discover_capabilities
from phlo.cli.contract import PhloCommand
from phlo.cli.infrastructure.container_backend import (
    ContainerBackend,
    select_project_container_backend,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import command_failed_error, json_envelope, service_unavailable_error
from phlo.config_schema import WapConfig
from phlo.infrastructure import load_wap_config
from phlo.logging import get_logger
from phlo.plugins.compose.secret_env import display_command
from phlo.runs.live import LiveRunView, run_failure_lines, run_result_lines
from phlo.runs.tree import RunTree

from phlo_dagster.containers import find_dagster_container
from phlo_dagster.materialization_command import build_materialization_command
from phlo_dagster.operations import wait_for_dagster_http
from phlo_dagster.settings import get_process_settings
from phlo_dagster.wap_endpoint import resolve_wap_access_token, resolve_wap_dagster_url
from phlo_dagster.wap_launch import WapLaunchError, prepare_wap_launch, submit_wap_launch


def _readable_output(lines: list[str], limit: int = 8) -> list[str]:
    """The last human-readable lines of process output (structured lines dropped)."""
    readable = [line.strip()[:240] for line in lines if line.strip()]
    return [line for line in readable if not line.startswith("{")][-limit:]


def unknown_selection_hint(lines: list[str], selection: str) -> list[str] | None:
    """Explain a selection that matched no asset, with the names that exist.

    Dagster answers an unknown name with a long error ending in the list of
    assets; on its own that list reads as output, not as the reason.
    """
    text = "\n".join(lines)
    if "no AssetsDefinition objects supply these keys" not in text:
        return None
    _, _, suggested = text.partition("did you mean")
    names = sorted(set(re.findall(r"[\"']([A-Za-z0-9_./]+)[\"']", suggested)))
    details = [f"No asset is called '{selection}'."]
    if names:
        details.append(f"Did you mean: {', '.join(names[:5])}")
    return details


def _materialization_failure(
    trees: list[RunTree],
    output: list[str],
    selection: str,
    returncode: int,
    output_json: bool,
) -> click.ClickException:
    """The error for a failed materialization, from the best evidence there is."""
    failed = next((tree for tree in trees if tree.failed), None)
    if failed is not None:
        if not output_json:
            # The run recorded why it failed: say that, not the last line the
            # process happened to print.
            click.echo("")
            for line in run_failure_lines(failed):
                click.echo(line)
        return command_failed_error(
            "materialization", exit_code=returncode, run=f"phlo logs --run {failed.run_id[:8]}"
        )
    unknown = unknown_selection_hint(output, selection)
    if unknown is not None:
        return command_failed_error(
            "materialization", exit_code=returncode, details=unknown, run="phlo status"
        )
    # Nothing was recorded, so the process output is all there is: show its
    # last lines rather than pointing at the service log, which never sees
    # what a one-off command printed.
    return command_failed_error(
        "materialization",
        exit_code=returncode,
        details=_readable_output(output) or None,
        run=f"phlo materialize {selection} --dry-run",
    )


def wait_for_dagster_runtime(
    container_name: str,
    timeout_seconds: float = 600.0,
    backend: ContainerBackend | None = None,
) -> None:
    """Wait until the Dagster container has finished entrypoint setup."""
    selected_backend = backend or select_project_container_backend()
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        result = subprocess.run(
            selected_backend.container_exec_cmd(
                container_name=container_name,
                command=[
                    "sh",
                    "-lc",
                    "test -f /tmp/phlo-dagster-ready "
                    "|| python -c 'import phlo_dagster.framework.definitions'",
                ],
            ),
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return
        _sleep(1)

    raise RuntimeError(
        "Dagster container is still finishing runtime setup. "
        "Inspect startup logs with: phlo services logs --tail 120 dagster"
    )


@click.command(
    cls=PhloCommand, help="Materialize Dagster assets via the configured container backend."
)
@click.argument("asset_name", required=False)
@click.option("-p", "--partition", help="Partition date (YYYY-MM-DD)")
@click.option(
    "--no-default-partition",
    is_flag=True,
    help="Do not default the partition to the latest complete day when --partition is omitted",
)
@click.option("--select", help="Asset selector expression")
@click.option(
    "--no-contract-refresh",
    is_flag=True,
    help="Skip automatic schema contract refresh before materialization",
)
@click.option("--dry-run", is_flag=True, help="Show command without executing")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@click.option("--environment", help="Configured WAP environment, otherwise default_environment.")
def materialize(
    asset_name: str | None,
    partition: Optional[str],
    no_default_partition: bool,
    select: Optional[str],
    no_contract_refresh: bool,
    dry_run: bool,
    output_json: bool = False,
    environment: str | None = None,
) -> None:
    """Materialize Dagster assets via the configured container backend.

    select overrides asset_name; no_contract_refresh skips automatic schema
    contract refresh; dry_run prints the command without executing. When the
    selected asset is partitioned, an omitted --partition defaults to the
    latest complete day of the default daily partitioning (today's partition
    does not exist until the day ends), so ad-hoc runs never execute
    partitioned assets unpartitioned; pass --no-default-partition to opt out.

    Raises: SystemExit on command failure or when the container backend is
    not found.
    """
    if not asset_name and not select:
        raise click.UsageError("Provide ASSET_NAME or --select.")
    partition_is_default = partition is None and not no_default_partition
    if partition_is_default:
        from phlo_dagster.partitions import daily_partition

        partition = daily_partition.get_last_partition_key()

    wap_config = load_wap_config()
    if wap_config.enabled:
        if not asset_name or select:
            raise click.UsageError(
                "WAP is enabled in phlo.yaml and requires one ASSET_NAME; --select is not supported."
            )
        _materialize_wap(wap_config, asset_name, partition, dry_run, output_json, environment)
        return
    if environment is not None:
        raise click.UsageError("--environment requires WAP to be enabled.")
    _materialize_container(
        _dagster_asset_path(asset_name) if asset_name else None,
        select,
        partition,
        no_contract_refresh,
        dry_run,
        output_json,
        partition_is_default=partition_is_default,
    )


def _dagster_asset_path(asset_name: str) -> str:
    """Return a Phlo asset key (``group.name``) in Dagster's ``group/name`` form.

    Phlo turns dots in asset keys into key path components, and the run output
    prints keys with dots, so the name a user copies from it must resolve.
    """
    if "/" in asset_name:
        return asset_name
    return asset_name.replace(".", "/")


def _materialize_wap(
    wap_config: WapConfig,
    asset_name: str,
    partition: str | None,
    dry_run: bool,
    output_json: bool,
    environment: str | None = None,
) -> None:
    from phlo_dagster.wap_context import select_wap_target

    select_wap_target(environment)
    dagster_url = resolve_wap_dagster_url(wap_config)
    access_token = resolve_wap_access_token(
        wap_config, dagster_url, get_process_settings().phlo_dagster_access_token
    )
    if getattr(wap_config, "requires_access_token", False) and not access_token:
        raise click.ClickException(
            "PHLO_DAGSTER_ACCESS_TOKEN is required for a non-local WAP Dagster endpoint."
        )
    logical_run_id = uuid.uuid4().hex
    if dry_run:
        if output_json:
            click.echo(
                json_envelope(
                    data={
                        "asset_name": asset_name,
                        "partition": partition,
                        "dagster_url": dagster_url,
                        "mode": "wap",
                    },
                    status="planned",
                    reason_code="materialization_planned",
                )
            )
            return
        click.echo(
            "WAP dry run - would launch "
            f"{asset_name} with logical run ID {logical_run_id} through {dagster_url}"
        )
        return

    # The webserver can accept the container-health signal before its
    # GraphQL route serves; a single launch attempt against the warming
    # server fails as ambiguous. Wait for HTTP first.
    asyncio.run(wait_for_dagster_http(dagster_url))
    discover_capabilities()
    wap_launch = prepare_wap_launch(logical_run_id=logical_run_id, environment=environment)
    try:
        run_id = asyncio.run(
            submit_wap_launch(
                wap_launch,
                config=wap_config,
                dagster_url=dagster_url,
                asset_key_path=asset_name,
                access_token=access_token,
                partition_key=partition,
            )
        )
    except WapLaunchError as exc:
        if output_json and exc.run_id:
            click.echo(
                json_envelope(
                    data={
                        "run_id": exc.run_id,
                        "logical_run_id": logical_run_id,
                        "branch": wap_launch.branch,
                    },
                    status="partial",
                    reason_code="launch_manifest_failed",
                    errors=[
                        "Dagster accepted the run, but its immutable launch manifest could not be stored. The branch was retained."
                    ],
                )
            )
            raise click.exceptions.Exit(1) from exc
        raise click.ClickException(str(exc)) from exc

    if output_json:
        click.echo(
            json_envelope(
                data={
                    "asset_name": asset_name,
                    "partition": partition,
                    "logical_run_id": logical_run_id,
                    "run_id": run_id,
                    "branch": wap_launch.branch,
                },
                status="submitted",
                reason_code="materialization_submitted",
            )
        )
        return
    click.echo(
        f"Launched WAP materialization for {asset_name} on {wap_launch.branch} "
        f"(logical run {logical_run_id}, Dagster run {run_id})"
    )


def _materialize_container(
    asset_name: str | None,
    select: str | None,
    partition: str | None,
    no_contract_refresh: bool,
    dry_run: bool,
    output_json: bool,
    *,
    partition_is_default: bool = False,
) -> None:
    effective_selection = select or asset_name or ""

    logger = get_logger("phlo.dagster.materialize", service="dagster")
    started_at = time.perf_counter()
    project_name = get_project_name()
    container_name = "dagster"
    logger.info(
        "dagster_materialize_command_started",
        asset_name=effective_selection,
        partition=partition,
        select=select,
        no_contract_refresh=no_contract_refresh,
        dry_run=dry_run,
        project_name=project_name,
    )

    try:
        backend = select_project_container_backend()

        container_name = find_dagster_container(project_name)
        if not dry_run:
            wait_for_dagster_runtime(container_name, backend=backend)

        session = f"cli{uuid.uuid4().hex[:12]}"
        cmd = build_materialization_command(
            backend,
            container_name,
            effective_selection,
            partition,
            refresh_contracts=not no_contract_refresh,
            partition_is_default=partition_is_default,
            session=session,
        )

        if dry_run:
            if output_json:
                click.echo(
                    json_envelope(
                        data={
                            "selection": effective_selection,
                            "partition": partition,
                            "argv": cmd,
                        },
                        status="planned",
                        reason_code="materialization_planned",
                    )
                )
                return
            click.echo("Dry run - would execute:\n")
            click.echo(display_command(cmd))
            logger.info(
                "dagster_materialize_command_completed",
                asset_name=effective_selection,
                partition=partition,
                select=select,
                no_contract_refresh=no_contract_refresh,
                dry_run=True,
                project_name=project_name,
                container_name=container_name,
                duration_seconds=round(time.perf_counter() - started_at, 3),
                returncode=0,
            )
            sys.exit(0)

        if not output_json:
            click.echo(f"Materializing {effective_selection}...\n")

        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        recent_output: deque[str] = deque(maxlen=20)
        live = LiveRunView(session, quiet=output_json)
        live.start()
        if process.stdout:
            for line in process.stdout:
                message = line.rstrip()
                if message:
                    recent_output.append(message)
                    logger.debug(
                        "dagster_materialize_process_output",
                        source="dagster",
                        line=message,
                    )
        returncode = process.wait()
        trees = live.finish()
        if returncode == 0:
            if output_json:
                click.echo(
                    json_envelope(
                        data={
                            "selection": effective_selection,
                            "partition": partition,
                            "returncode": returncode,
                        },
                        reason_code="materialization_completed",
                    )
                )
            else:
                for line in run_result_lines(trees):
                    click.echo(line)
                click.echo(f"\nSuccessfully materialized {effective_selection}")
            logger.info(
                "dagster_materialize_command_completed",
                asset_name=effective_selection,
                partition=partition,
                select=select,
                no_contract_refresh=no_contract_refresh,
                dry_run=False,
                project_name=project_name,
                container_name=container_name,
                duration_seconds=round(time.perf_counter() - started_at, 3),
                returncode=returncode,
            )
        else:
            logger.error(
                "dagster_materialize_command_failed",
                asset_name=effective_selection,
                partition=partition,
                select=select,
                no_contract_refresh=no_contract_refresh,
                dry_run=False,
                project_name=project_name,
                container_name=container_name,
                duration_seconds=round(time.perf_counter() - started_at, 3),
                returncode=returncode,
            )
            raise _materialization_failure(
                trees, list(recent_output), effective_selection, returncode, output_json
            )
    except FileNotFoundError:
        logger.error(
            "dagster_materialize_command_failed",
            asset_name=effective_selection,
            partition=partition,
            select=select,
            no_contract_refresh=no_contract_refresh,
            dry_run=dry_run,
            project_name=project_name,
            duration_seconds=round(time.perf_counter() - started_at, 3),
            error="docker_not_found_or_container_not_running",
            exc_info=True,
        )
        raise service_unavailable_error(container_name) from None
    except RuntimeError as exc:
        logger.error(
            "dagster_materialize_service_unavailable",
            asset_name=effective_selection,
            partition=partition,
            select=select,
            no_contract_refresh=no_contract_refresh,
            dry_run=dry_run,
            project_name=project_name,
            duration_seconds=round(time.perf_counter() - started_at, 3),
            error=str(exc),
            exc_info=True,
        )
        raise service_unavailable_error("dagster") from exc
    except click.ClickException:
        raise
    except Exception as exc:
        logger.error(
            "dagster_materialize_command_failed",
            asset_name=effective_selection,
            partition=partition,
            select=select,
            no_contract_refresh=no_contract_refresh,
            dry_run=dry_run,
            project_name=project_name,
            duration_seconds=round(time.perf_counter() - started_at, 3),
            error=str(exc),
            exc_info=True,
        )
        raise
