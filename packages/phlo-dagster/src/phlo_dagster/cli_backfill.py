"""Backfill command for partitioned asset materialization.

This module implements the `phlo backfill` CLI command, enabling batch
materialization of partitioned Dagster assets across date ranges. It
supports parallel execution, resume capability, and dry-run preview.

Features:
    - Date range or explicit partition list modes
    - Parallel execution with configurable workers
    - Resume capability via state file persistence
    - Dry-run mode for previewing operations
    - Rate limiting with delay between executions
    - Progress tracking with Rich UI
    - Container backend execution

State Management:
    Backfill state is persisted to `.phlo/backfill_state.json` to enable
    resume after interruption. State includes asset name, completed
    partitions, and remaining work.

Execution:
    Backfills run via the selected container backend into the Dagster container, enabling
    access to the full Dagster environment while maintaining isolation
    from the host system.

Example:
    CLI usage::

        phlo backfill dlt_orders --start-date 2024-01-01 --end-date 2024-01-31
        phlo backfill dlt_orders --partitions 2024-01-01,2024-01-15,2024-01-31
        phlo backfill dlt_orders --start-date 2024-01-01 --end-date 2024-12-31 --parallel 4
        phlo backfill --resume
        phlo backfill dlt_orders --start-date 2024-01-01 --end-date 2024-01-31 --dry-run

"""

import asyncio
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from time import sleep as _sleep
from typing import Any

import click
from phlo.application.discovery import discover_capabilities
from phlo.cli.backfill import days_to_build, refuse_timeout_without_wap, stopped_elsewhere
from phlo.cli.contract import PhloCommand
from phlo.cli.infrastructure.container_backend import (
    ContainerBackend,
    select_project_container_backend,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.launcher_link import linked_process, unlink
from phlo.cli.output import json_envelope, service_unavailable_error, user_error
from phlo.cli.starts_runs import starts_runs
from phlo.config.env import resolve_project_root
from phlo.config_schema import WapConfig
from phlo.infrastructure import load_wap_config
from phlo.logging import get_logger
from phlo.orchestrators.backfill_stops import stoppable
from phlo.orchestrators.backfills import BACKFILL_TAG, backfill_tags
from phlo.orchestrators.turned_off import left_out_words
from phlo.orchestrators.wap.context import WapPartitioning
from phlo.orchestrators.wap.launch import (
    WapLaunch,
    WapLaunchError,
    prepare_wap_launch,
    wap_lifecycle_lock,
)
from phlo.orchestrators.wap.serial import WaitInLineTimeout, waiting_in_line
from phlo.plugins.compose.secret_env import display_command
from phlo.runs import journal
from phlo.runs.tree import build_run_tree
from phlo.wap_evidence import WapEvidence
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table
from rich.text import Text

from phlo_dagster.containers import find_dagster_container
from phlo_dagster.materialization_command import build_materialization_command
from phlo_dagster.operations import find_materialization_run, get_run_status, wait_for_dagster_http
from phlo_dagster.reload_code import load_changed_code
from phlo_dagster.settings import WapBackfillSettings, get_process_settings
from phlo_dagster.startup_wait import wait_for_dagster_runtime
from phlo_dagster.wap_endpoint import resolve_wap_access_token, resolve_wap_dagster_url
from phlo_dagster.wap_launch import submit_wap_launch
from phlo_dagster.wap_selection import WapSelection, WapSelectionError, resolve_wap_selection

console = Console()
logger = get_logger(__name__)
# How long runs that are being cancelled get before their commands are ended.
_UNWIND_SECONDS = 15.0
BACKFILL_STATE_FILE = Path(".phlo/backfill_state.json")


def _serialize_backfill(callback: Callable[..., Any]) -> Callable[..., Any]:
    """One CLI owns the checkpoint and its external effects until it exits."""

    @wraps(callback)
    def execute(*args: Any, **kwargs: Any) -> Any:
        from phlo_dagster.cli_materialize import launches_wap_in_stack, run_in_stack

        if launches_wap_in_stack(load_wap_config()):
            # The launcher in the stack owns the checkpoint (the same file,
            # through the project mount), so the host takes no lock.
            return run_in_stack(
                _in_stack_backfill_args(**kwargs), dry_run=bool(kwargs.get("dry_run"))
            )
        if kwargs.get("dry_run"):
            return callback(*args, **kwargs)
        try:
            with wap_lifecycle_lock(BACKFILL_STATE_FILE, blocking=False):
                return callback(*args, **kwargs)
        except BlockingIOError as exc:
            raise click.ClickException("Another backfill owns this project's checkpoint") from exc

    return execute


def _backfill_target(asset_name: str | None, select: str | None) -> str | None:
    """The one asset name or selection expression a backfill builds."""
    if select and asset_name:
        raise click.UsageError("Give ASSET_NAME or --select, not both.")
    return select or asset_name


def _in_stack_backfill_args(**options: Any) -> list[str]:
    """The same ``phlo backfill`` invocation, to run in the Dagster container."""
    command = ["phlo", "backfill"]
    if options.get("asset_name"):
        command.append(options["asset_name"])
    for name in ("select", "start_date", "end_date", "partitions", "environment"):
        if options.get(name):
            command.extend([f"--{name.replace('_', '-')}", str(options[name])])
    for name in ("parallel", "delay"):
        if options.get(name) not in (None, 1, 0.0):
            command.extend([f"--{name}", str(options[name])])
    if options.get("timeout") is not None:
        command.extend(["--timeout", f"{options['timeout']:g}"])
    for flag, name in (("--resume", "resume"), ("--dry-run", "dry_run"), ("--json", "output_json")):
        if options.get(name):
            command.append(flag)
    return command


@click.command(
    cls=PhloCommand, help="Run asset materialization across a date range with parallel execution."
)
@click.argument("asset_name", required=False)
@click.option(
    "--start-date",
    type=str,
    help="Start date (YYYY-MM-DD)",
)
@click.option(
    "--end-date",
    type=str,
    help="End date (YYYY-MM-DD); the latest complete day if left out",
)
@click.option(
    "--partitions",
    type=str,
    help="Comma-separated partition dates (YYYY-MM-DD,YYYY-MM-DD,...)",
)
@click.option(
    "--parallel",
    type=int,
    default=1,
    help="Number of concurrent partitions to process (default: 1; WAP runs serialize through promotion)",
)
@click.option(
    "--resume",
    is_flag=True,
    default=False,
    help="Resume last backfill, skipping completed partitions",
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Show what would be executed without running",
)
@click.option(
    "--delay",
    type=float,
    default=0.0,
    help="Delay between parallel executions in seconds (rate limiting)",
)
@click.option(
    "--select",
    help="Asset selector expression (group:, tag:, +asset, asset+, comma list) instead of ASSET_NAME",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@click.option("--environment", help="Configured WAP environment, otherwise default_environment.")
@click.option(
    "--timeout",
    type=click.FloatRange(min=1),
    help="With WAP, seconds to wait for each partition to be published (default 3600)",
)
@_serialize_backfill
@starts_runs
def backfill(
    asset_name: str | None,
    start_date: str | None,
    end_date: str | None,
    partitions: str | None,
    parallel: int,
    resume: bool,
    dry_run: bool,
    delay: float,
    output_json: bool = False,
    environment: str | None = None,
    select: str | None = None,
    timeout: float | None = None,
):
    """Run asset materialization across a date range with parallel execution.

    Invoked either with a --start-date/--end-date range, explicit
    comma-separated --partitions, or --resume to continue an interrupted
    backfill from its persisted state. Exits non-zero on validation or
    backfill failure. ``--select`` backfills a selection: one run per
    partition builds every selected asset (under WAP, published as one commit).
    """
    asset_name = _backfill_target(asset_name, select)
    # With --json the result document is the whole output: no banner or progress.
    console = Console(stderr=True, quiet=True) if output_json else globals()["console"]
    logger.info(
        "dagster_backfill_command_started",
        asset_name=asset_name,
        start_date=start_date,
        end_date=end_date,
        has_partitions=partitions is not None,
        parallel=parallel,
        resume=resume,
        dry_run=dry_run,
        delay=delay,
    )

    asset_name, partition_dates, completed_partitions, in_flight_wap = _plan_backfill(
        asset_name, start_date, end_date, partitions, resume=resume
    )

    # Validate parallel value
    if parallel < 1:
        logger.error("dagster_backfill_parallel_invalid", parallel=parallel)
        raise click.BadParameter("must be 1 or more", param_hint="--parallel")

    wap_config = load_wap_config()
    if environment is not None and not wap_config.enabled:
        raise click.UsageError("--environment requires WAP to be enabled.")
    refuse_timeout_without_wap(timeout)

    # Display backfill plan
    console.print("\n[bold blue]📦 Asset Backfill[/bold blue]\n")
    console.print(f"[cyan]Asset:[/cyan] {asset_name}")
    console.print(f"[cyan]Total partitions:[/cyan] {len(partition_dates)}")
    console.print(f"[cyan]Parallel workers:[/cyan] {parallel}")

    if completed_partitions:
        console.print(f"[yellow]Already completed:[/yellow] {len(completed_partitions)}")
        console.print(f"[yellow]Remaining:[/yellow] {len(partition_dates)}")
    saved_context = None
    if wap_config.enabled:
        from phlo.orchestrators.wap.context import select_wap_target

        saved_context = _load_backfill_state().get("wap_context") if resume else None
        if resume and partition_dates and not saved_context:
            raise click.ClickException(
                "Legacy WAP backfill has no routing proof; review retained runs and start a new backfill"
            )
        if saved_context:
            environment = environment if environment is not None else saved_context["environment"]
        environment, _target = select_wap_target(environment)
        if saved_context and saved_context["environment"] != environment:
            raise click.ClickException(
                "WAP backfill context drift; review retained runs before resuming"
            )

    if dry_run:
        _display_dry_run(
            console,
            asset_name,
            partition_dates,
            completed_partitions,
            parallel=parallel,
            wap_config=wap_config,
            output_json=output_json,
        )
        return

    if not partition_dates:
        logger.info("dagster_backfill_no_partitions", asset_name=asset_name)
        if output_json:
            click.echo(
                json_envelope(
                    data={"asset_name": asset_name, "partitions": []}, reason_code="no_partitions"
                )
            )
        else:
            console.print("[yellow]No partitions to backfill[/yellow]")
        return

    saved_tags = _load_backfill_state().get("tags") if resume else None
    tags = saved_tags or backfill_tags(partition_dates)
    driven = stoppable(
        resolve_project_root(),
        tags.get(BACKFILL_TAG),
        resumed=saved_tags is not None,
        interrupt=stopped_elsewhere,
    )
    if wap_config.enabled:
        dagster_url = resolve_wap_dagster_url(wap_config)
        access_token = resolve_wap_access_token(
            wap_config, dagster_url, get_process_settings().phlo_dagster_access_token
        )
        if getattr(wap_config, "requires_access_token", False) and not access_token:
            raise click.ClickException(
                "PHLO_DAGSTER_ACCESS_TOKEN is required for a non-local WAP Dagster endpoint."
            )
        # Same warming-webserver race as a single-partition WAP launch: wait
        # once before the first partition instead of failing it as ambiguous.
        asyncio.run(wait_for_dagster_http(dagster_url))
        load_changed_code(resolve_project_root())
        discover_capabilities()
        try:
            with driven:
                _run_wap_backfill(
                    asset_name,
                    partition_dates,
                    wap_config=wap_config,
                    dagster_url=dagster_url,
                    access_token=access_token,
                    completed_partitions=completed_partitions,
                    requested_parallel=parallel,
                    in_flight_wap=in_flight_wap,
                    output_json=output_json,
                    environment=environment,
                    expected_context=saved_context,
                    timeout_seconds=timeout,
                    tags=tags,
                )
        except click.ClickException as exc:
            if not output_json:
                raise
            saved = _load_backfill_state() if BACKFILL_STATE_FILE.exists() else {}
            click.echo(
                json_envelope(
                    data=saved,
                    status="partial"
                    if saved.get("completed_partitions") or saved.get("in_flight_wap")
                    else "error",
                    reason_code="backfill_incomplete",
                    errors=[exc.format_message()],
                    next_steps=[
                        {
                            "command": "phlo backfill --resume --json",
                            "when": "after resolving the lifecycle failure",
                        }
                    ],
                )
            )
            raise click.exceptions.Exit(1) from exc

        return

    # Run backfill with progress tracking
    console.print()
    with driven:
        _run_backfill(
            asset_name,
            partition_dates,
            parallel=parallel,
            delay=delay,
            completed_partitions=completed_partitions,
            output_json=output_json,
            tags=tags,
        )


def _plan_backfill(
    asset_name: str | None,
    start_date: str | None,
    end_date: str | None,
    partitions: str | None,
    *,
    resume: bool,
) -> tuple[str, list[str], list[str], dict[str, dict[str, str]]]:
    """Read resume state or validate explicit inputs before validating worker count."""
    if resume:
        if not BACKFILL_STATE_FILE.exists():
            logger.error(
                "dagster_backfill_resume_state_missing",
                state_file=str(BACKFILL_STATE_FILE),
            )
            raise user_error(
                "No backfill state found, so there is nothing to resume.",
                reason_code="backfill_state_missing",
            )
        try:
            state = _load_backfill_state()
            asset_name = state.get("asset_name")
            partition_dates = state.get("remaining_partitions", [])
            completed_partitions = state.get("completed_partitions", [])
            in_flight_wap = state.get("in_flight_wap", {})
        except Exception as e:
            logger.error(
                "dagster_backfill_resume_state_read_failed",
                state_file=str(BACKFILL_STATE_FILE),
                error=str(e),
                exc_info=True,
            )
            raise user_error(
                f"Could not read the backfill state in {BACKFILL_STATE_FILE}.",
                reason_code="backfill_state_unreadable",
            ) from e
    else:
        partition_dates = days_to_build(start_date, end_date, partitions)
        if not asset_name:
            logger.error("dagster_backfill_asset_name_missing")
            raise user_error(
                "Pass the asset to backfill.", reason_code="missing_input", exit_code=2
            )
        completed_partitions = []
        in_flight_wap = {}
    if not asset_name:
        logger.error("dagster_backfill_asset_name_missing")
        raise user_error(
            f"The backfill state in {BACKFILL_STATE_FILE} names no asset, so it cannot resume.",
            reason_code="backfill_state_unreadable",
        )
    return str(asset_name), partition_dates, completed_partitions, in_flight_wap


def _display_dry_run(
    console: Console,
    asset_name: str,
    partition_dates: list[str],
    completed_partitions: list[str],
    *,
    parallel: int,
    wap_config: WapConfig,
    output_json: bool,
) -> None:
    """Render a machine plan or the first five launches without executing them."""
    if output_json:
        click.echo(
            json_envelope(
                data={
                    "asset_name": asset_name,
                    "partitions": partition_dates,
                    "completed_partitions": completed_partitions,
                    "parallel": 1 if wap_config.enabled else parallel,
                    "mode": "wap" if wap_config.enabled else "container",
                },
                status="planned",
                reason_code="backfill_planned",
            )
        )
        return
    logger.info(
        "dagster_backfill_dry_run",
        asset_name=asset_name,
        partition_count=len(partition_dates),
    )
    console.print("\n[yellow]Dry run - showing first 5 commands:[/yellow]\n")
    dagster_url = resolve_wap_dagster_url(wap_config) if wap_config.enabled else None
    for date in partition_dates[:5]:
        if wap_config.enabled:
            console.print(
                f"[dim]GraphQL WAP launch {asset_name} partition {date} through {dagster_url}[/dim]"
            )
        else:
            cmd = build_materialization_command(
                select_project_container_backend(), "dagster", asset_name, date
            )
            console.print(display_command(cmd), style="dim", markup=False, soft_wrap=True)
    if len(partition_dates) > 5:
        console.print(f"[dim]... and {len(partition_dates) - 5} more[/dim]")


def _run_wap_backfill(
    asset_name: str,
    partition_dates: list[str],
    *,
    wap_config: WapConfig,
    dagster_url: str,
    access_token: str | None,
    completed_partitions: list[str] | None = None,
    requested_parallel: int = 1,
    in_flight_wap: dict[str, dict[str, str]] | None = None,
    output_json: bool = False,
    environment: str | None = None,
    expected_context: dict[str, str] | None = None,
    timeout_seconds: float | None = None,
    tags: dict[str, str] | None = None,
) -> None:
    """Run each WAP partition through promotion before creating the next branch.

    A WAP branch is based on the selected environment ref and can only be promoted against that
    snapshot. Consequently, partitions targeting one branch cannot safely
    overlap, even when the caller requested multiple workers.
    """
    console = Console(stderr=True, quiet=True) if output_json else globals()["console"]
    completed = completed_partitions or []
    remaining = [date for date in partition_dates if date not in completed]
    successful: list[str] = []
    runs: list[dict[str, str]] = []
    in_flight_wap = dict(in_flight_wap or {})
    from phlo.orchestrators.wap.context import resolve_wap_context

    context = resolve_wap_context(environment)
    if expected_context and expected_context != context.to_dict():
        raise click.ClickException(
            "WAP backfill context drift; review retained runs before resuming"
        )
    if (
        wap_config.repository_location_name is not None
        and wap_config.repository_location_name != context.location
    ):
        raise click.ClickException("WAP backfill location does not match selected environment")
    if requested_parallel > 1:
        console.print(
            "[yellow]WAP backfills serialize partitions through promotion; "
            "--parallel is limited to 1 for this target.[/yellow]"
        )

    selection: WapSelection | None = None
    tags = tags or backfill_tags(remaining)

    def selected_assets() -> WapSelection:
        nonlocal selection
        if selection is None:
            selection = _resolve_backfill_selection(
                asset_name, wap_config, dagster_url, access_token, context.location
            )
        return selection

    def checkpoint() -> None:
        _save_backfill_state(
            asset_name,
            [date for date in partition_dates if date not in completed + successful],
            completed + successful,
            in_flight_wap=in_flight_wap,
            wap_context=context.to_dict(),
            tags=tags,
        )

    # A GraphQL launch carries no env vars — the worker sees the
    # file-sourced project environment and decides pretty/console itself at
    # scope entry, where whether the SDK can drive the drain is knowable.
    for partition_date in remaining:
        try:
            lifecycle = in_flight_wap.get(partition_date)
            if lifecycle:
                logical_run_id = lifecycle["logical_run_id"]
                dagster_run_id = _recover_wap_partition(
                    lifecycle, dagster_url=dagster_url, access_token=access_token
                )
                checkpoint()
                console.print(
                    f"Reconciling WAP backfill {partition_date} from logical run {logical_run_id}"
                )
            else:
                logical_run_id = f"backfill-{uuid.uuid4().hex}"
                assets = selected_assets()
                lifecycle = {"logical_run_id": logical_run_id, "phase": "preparing"}
                in_flight_wap[partition_date] = lifecycle
                checkpoint()
                # Each partition's run also rebuilds the selection's
                # unpartitioned assets, so every publication is consistent.
                launch = _prepare_partition_in_line(
                    logical_run_id,
                    assets,
                    partition_date,
                    environment=context.environment,
                    timeout_seconds=timeout_seconds,
                    console=console,
                )
                lifecycle["phase"] = "submitting"
                checkpoint()
                try:
                    dagster_run_id = asyncio.run(
                        submit_wap_launch(
                            launch,
                            config=wap_config,
                            dagster_url=dagster_url,
                            asset_key_path=assets.keys[0],
                            access_token=access_token,
                            partition_key=partition_date,
                            extra_tags=tags,
                        )
                    )
                except WapLaunchError as exc:
                    if exc.rejected:
                        raise WapLifecycleTerminalError(
                            f"WAP partition {partition_date} was not submitted: {exc}"
                        ) from exc
                    lifecycle["phase"] = "submission_unknown"
                    if exc.run_id:
                        lifecycle["dagster_run_id"] = exc.run_id
                    checkpoint()
                    raise click.ClickException(f"WAP partition {partition_date}: {exc}") from exc
                lifecycle.update(phase="launched", dagster_run_id=dagster_run_id)
                checkpoint()
            runs.append(
                {
                    "partition": partition_date,
                    "logical_run_id": logical_run_id,
                    "run_id": dagster_run_id,
                }
            )
            console.print(
                f"Waiting for WAP backfill {partition_date} (logical run {logical_run_id})"
            )
            _wait_for_wap_lifecycle(
                logical_run_id=logical_run_id,
                dagster_run_id=dagster_run_id,
                dagster_url=dagster_url,
                access_token=access_token,
                timeout_seconds=timeout_seconds,
            )
        except WapLifecycleTerminalError:
            in_flight_wap.pop(partition_date, None)
            checkpoint()
            raise
        except Exception:
            checkpoint()
            raise
        successful.append(partition_date)
        in_flight_wap.pop(partition_date, None)
        checkpoint()
    _remove_backfill_state()
    if output_json:
        click.echo(
            json_envelope(
                data={
                    "asset_name": asset_name,
                    "successful": successful,
                    "completed_partitions": completed,
                    "promoted": True,
                    "runs": runs,
                },
                reason_code="backfill_completed",
            )
        )
    else:
        console.print("\n[green]✓ WAP backfill complete and promoted![/green]")


def _prepare_partition_in_line(
    logical_run_id: str,
    assets: WapSelection,
    partition_date: str,
    *,
    environment: str | None,
    timeout_seconds: float | None,
    console: Console,
) -> Any:
    """Prepare a partition's launch once earlier WAP runs of its assets settled.

    A schedule, watch or person may still be running these assets; two runs of
    one table cannot both publish, so the partition waits for them and stages
    on what they published. A timeout prepares nothing, so it ends the
    backfill as a terminal failure and a resume starts the partition afresh.
    """
    try:
        with waiting_in_line(
            logical_run_id,
            assets.keys,
            timeout_seconds=timeout_seconds or WapBackfillSettings().timeout_seconds,
            on_wait=lambda blockers: console.print(
                f"Partition {partition_date} waits for earlier WAP runs of its assets: "
                + ", ".join(blockers)
            ),
        ):
            return prepare_wap_launch(
                logical_run_id=logical_run_id,
                environment=environment,
                asset_selection=assets.keys,
                partitioning=WapPartitioning(partition_date, assets.partitioned_keys),
            )
    except WaitInLineTimeout as exc:
        raise WapLifecycleTerminalError(
            f"{exc}. Nothing was launched for partition {partition_date}."
        ) from exc


class WapLifecycleTerminalError(click.ClickException):
    """A run or promotion reached a terminal failure state."""


def _resolve_backfill_selection(
    selection: str,
    wap_config: WapConfig,
    dagster_url: str,
    access_token: str | None,
    location: str,
) -> WapSelection:
    """The assets every new partition run of a WAP backfill builds.

    The partitioned ones build that partition; unpartitioned ones in the
    selection are rebuilt whole in each partition's run.
    """
    try:
        resolved = asyncio.run(
            resolve_wap_selection(
                dagster_url=dagster_url,
                selection=selection,
                job_name=wap_config.job_name,
                location=location,
                repository=wap_config.repository_name,
                access_token=access_token,
            )
        )
    except WapSelectionError as exc:
        raise WapLifecycleTerminalError(str(exc)) from exc
    if resolved.left_out:
        click.echo(left_out_words(resolved.left_out), err=True)
    if not resolved.partitioned:
        raise WapLifecycleTerminalError(
            f"{selection} is not partitioned; materialize it with phlo materialize."
        )
    return resolved


def _recover_wap_partition(
    lifecycle: dict[str, str], *, dagster_url: str, access_token: str | None
) -> str:
    """Reconcile a retained identity without ever submitting a second run."""
    run_id = lifecycle.get("dagster_run_id")
    if lifecycle.get("phase") == "preparing":
        raise click.ClickException(
            "WAP preparation was interrupted; retained identity needs review"
        )
    if not run_id:
        run = asyncio.run(
            find_materialization_run(
                dagster_url=dagster_url,
                idempotency_key=lifecycle["logical_run_id"],
                access_token=access_token,
            )
        )
        if run is None:
            raise click.ClickException(
                "WAP submission outcome remains unknown; retained identity needs reconciliation"
            )
        run_id = run["runId"]
    if lifecycle.get("phase") not in {None, "launched"}:
        launch = WapLaunch.recover(lifecycle["logical_run_id"])
        if not launch.record_launch_result(status="launched", dagster_run_id=run_id):
            raise click.ClickException("Cannot persist recovered WAP acknowledgement; run retained")
    lifecycle.update(phase="launched", dagster_run_id=run_id)
    return run_id


def _wait_for_wap_lifecycle(
    *,
    logical_run_id: str,
    dagster_run_id: str,
    dagster_url: str,
    access_token: str | None,
    timeout_seconds: float | None = None,
) -> None:
    """Wait for both Dagster completion and the WAP promotion receipt.

    ``timeout_seconds`` (``--timeout``) overrides PHLO_WAP_BACKFILL_TIMEOUT_SECONDS.
    """
    settings = WapBackfillSettings()
    timeout_seconds = timeout_seconds or settings.timeout_seconds
    poll_seconds = settings.poll_seconds
    deadline = time.monotonic() + timeout_seconds
    max_poll_failures = 5
    poll_failures = 0
    terminal_run_failures = {"FAILURE", "CANCELED", "ABORTED"}
    while time.monotonic() < deadline:
        try:
            status = asyncio.run(
                get_run_status(
                    dagster_url=dagster_url, run_id=dagster_run_id, access_token=access_token
                )
            ).upper()
            report = WapEvidence(
                Path(get_process_settings().get("PHLO_PROJECT_PATH", "."))
            ).read_report(logical_run_id)
        except Exception as exc:
            poll_failures += 1
            # Transient poll failures (Dagster restarts, network blips) are
            # tolerated with capped exponential backoff before giving up;
            # the run itself is untouched and --resume can retry later.
            if poll_failures >= max_poll_failures:
                raise click.ClickException(
                    f"WAP lifecycle polling failed {poll_failures} times for logical run "
                    f"{logical_run_id}: {exc}"
                ) from exc
            _sleep(min(poll_seconds * (2**poll_failures), 30))
            continue
        poll_failures = 0
        if status in terminal_run_failures:
            raise WapLifecycleTerminalError(
                f"WAP backfill Dagster run failed for logical run {logical_run_id}: {status}"
            )
        report_status = report.get("status") if report else None
        if report_status == "promoted":
            return
        if report_status in {"failed", "cancelled", "launch_rejected"}:
            reason = report.get("failure_reason", report_status) if report else report_status
            raise WapLifecycleTerminalError(
                f"WAP backfill run was not published for logical run {logical_run_id}: {reason}"
            )
        if report_status in {"promotion_failed", "promotion_blocked", "launch_ambiguous"}:
            reason = report.get("failure_reason", report_status) if report else report_status
            raise click.ClickException(
                f"WAP publication needs reconciliation for logical run {logical_run_id}: {reason}"
            )
        _sleep(poll_seconds)
    raise user_error(
        f"Timed out waiting for WAP lifecycle of logical run {logical_run_id}.",
        run="phlo backfill --resume",
        reason_code="wap_lifecycle_timeout",
    )


class _Launches:
    """The commands of one backfill: when each may start, and how to stop them all."""

    def __init__(self, delay: float = 0.0) -> None:
        self._delay = delay
        self._turn = threading.Lock()
        self._last = -math.inf
        self._stopping = threading.Event()
        self._guard = threading.Lock()
        self._running: set[subprocess.Popen[str]] = set()

    def my_turn(self) -> bool:
        """Wait until ``--delay`` has passed since another started or ended; false when stopped."""
        with self._turn:
            while not self._stopping.is_set():
                left = self._last + self._delay - time.monotonic()
                if left <= 0:
                    self._last = time.monotonic()
                    return True
                self._stopping.wait(left)
        return False

    def run(self, command: list[str]) -> tuple[int, str]:
        """Run ``command`` to its end; returns its exit code and output."""
        with linked_process(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        ) as process:
            with self._guard:
                self._running.add(process)
                stopping = self._stopping.is_set()
            try:
                if stopping:
                    unlink(process)
                output = process.stdout.read() if process.stdout is not None else ""
                process.wait()
            finally:
                with self._guard:
                    self._running.discard(process)
                self._last = time.monotonic()
        return process.returncode, output

    def stop(self) -> None:
        """Start nothing more, and have the runs that are going cancelled."""
        self._stopping.set()
        until = time.monotonic() + _UNWIND_SECONDS
        with self._guard:
            running = list(self._running)
        for process in running:
            unlink(process)
        for process in running:
            try:
                process.wait(max(0.1, until - time.monotonic()))
            except subprocess.TimeoutExpired:
                process.kill()


@contextmanager
def _stopped_with(
    launches: _Launches, executor: ThreadPoolExecutor
) -> Generator[ThreadPoolExecutor]:
    """``executor``, which on Ctrl-C drops what waits and ends what runs."""
    try:
        yield executor
    except BaseException:
        click.echo("\nStopping. Carry on with what is left with: phlo backfill --resume", err=True)
        launches.stop()
        executor.shutdown(wait=True, cancel_futures=True)
        raise
    executor.shutdown(wait=True)


def _run_backfill(
    asset_name: str,
    partition_dates: list[str],
    parallel: int = 1,
    delay: float = 0.0,
    completed_partitions: list[str] | None = None,
    output_json: bool = False,
    tags: dict[str, str] | None = None,
) -> None:
    """
    Execute the backfill across partition dates with a worker pool,
    persisting state periodically so an interrupted run can resume.
    """
    if completed_partitions is None:
        completed_partitions = []

    # Filter out completed partitions
    remaining = [d for d in partition_dates if d not in completed_partitions]
    total = len(partition_dates)
    already_done = len(completed_partitions)

    successful: list[str] = []
    failed: list[dict[str, str]] = []
    start_time = datetime.now(UTC).isoformat()
    logger.info(
        "dagster_backfill_execution_started",
        asset_name=asset_name,
        total_partitions=total,
        remaining_partitions=len(remaining),
        completed_partitions=already_done,
        parallel=parallel,
        delay=delay,
    )
    try:
        backend = select_project_container_backend()
        container_name = find_dagster_container(get_project_name())
        wait_for_dagster_runtime(container_name, backend=backend)
    except FileNotFoundError as exc:
        logger.error(
            "dagster_backfill_service_unavailable",
            asset_name=asset_name,
            error=str(exc),
            exc_info=True,
        )
        raise service_unavailable_error("dagster") from exc
    except RuntimeError as exc:
        logger.error(
            "dagster_backfill_service_unavailable",
            asset_name=asset_name,
            error=str(exc),
            exc_info=True,
        )
        raise click.ClickException(str(exc)) from exc

    # The whole plan first: what is left can be resumed however this ends.
    tags = tags or backfill_tags(remaining)
    _save_backfill_state(asset_name, remaining, completed_partitions, tags=tags)
    launches = _Launches(delay)

    # Use ThreadPoolExecutor for parallel execution
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        transient=True,
        disable=output_json,
    ) as progress:
        task = progress.add_task(f"[cyan]Backfilling {asset_name}...", total=total)

        with _stopped_with(launches, ThreadPoolExecutor(max_workers=parallel)) as executor:
            # Submit all tasks
            future_to_date = {
                executor.submit(
                    _materialize_partition,
                    asset_name,
                    date,
                    launches,
                    container_name,
                    backend,
                    tags,
                ): date
                for date in remaining
            }

            # Process completed tasks
            completed_count = already_done
            for future in as_completed(future_to_date):
                date = future_to_date[future]
                try:
                    success, output = future.result()
                    if success:
                        successful.append(date)
                        completed_count += 1
                        progress.update(
                            task,
                            completed=completed_count,
                            description=f"[green]✓ Completed {completed_count}/{total}[/green]",
                        )
                    else:
                        logger.warning(
                            "dagster_backfill_partition_failed",
                            asset_name=asset_name,
                            partition_date=date,
                        )
                        failed.append({"date": date, "error": output})
                        progress.update(
                            task,
                            description=f"[yellow]⚠ Failed {date}[/yellow]",
                        )
                except Exception as e:
                    logger.error(
                        "dagster_backfill_partition_execution_failed",
                        asset_name=asset_name,
                        partition_date=date,
                        error=str(e),
                        exc_info=True,
                    )
                    failed.append({"date": date, "error": str(e)})
                    progress.update(
                        task,
                        description=f"[red]✗ Error {date}[/red]",
                    )

                # Update state file periodically
                done = completed_partitions + successful
                _save_backfill_state(
                    asset_name,
                    [d for d in remaining if d not in successful],
                    done,
                    emit_log=False,
                    tags=tags,
                )

    # Display results
    if not output_json:
        console.print()
    results = {
        "asset_name": asset_name,
        "start_time": start_time,
        "total_partitions": total,
        "completed_partitions": completed_partitions,
        "successful": successful,
        "failed": failed,
    }
    logger.info(
        "dagster_backfill_execution_finished",
        asset_name=asset_name,
        total_partitions=total,
        successful=len(successful),
        failed=len(failed),
    )

    # Clean up state file on success
    if not failed:
        _remove_backfill_state()
    else:
        # Save final state for resume
        done = completed_partitions + successful
        remaining_after = [d for d in partition_dates if d not in done]
        _save_backfill_state(asset_name, remaining_after, done, emit_log=True, tags=tags)
    if output_json:
        click.echo(
            json_envelope(
                data=results,
                status=("partial" if successful or completed_partitions else "error")
                if failed
                else "success",
                reason_code="backfill_incomplete" if failed else "backfill_completed",
                errors=[f"{item['date']}: {item['error']}" for item in failed],
                next_steps=[
                    {
                        "command": "phlo backfill --resume --json",
                        "when": "after resolving partition failures",
                    }
                ]
                if failed
                else [],
            )
        )
        if failed:
            raise click.exceptions.Exit(1)
    else:
        _display_backfill_results(results)


def _load_backfill_state() -> dict[str, Any]:
    """Read the persisted backfill state file and return its dictionary;
    failures to read are logged and re-raised.
    """
    logger.info(
        "dagster_backfill_state_load_started",
        state_file=str(BACKFILL_STATE_FILE),
    )
    try:
        state = json.loads(BACKFILL_STATE_FILE.read_text())
        logger.info(
            "dagster_backfill_state_load_completed",
            state_file=str(BACKFILL_STATE_FILE),
            asset_name=state.get("asset_name"),
            remaining_partition_count=len(state.get("remaining_partitions", [])),
            completed_partition_count=len(state.get("completed_partitions", [])),
        )
        return state
    except Exception as exc:
        logger.error(
            "dagster_backfill_state_load_failed",
            state_file=str(BACKFILL_STATE_FILE),
            error=str(exc),
            exc_info=True,
        )
        raise


def _materialize_partition(
    asset_name: str,
    partition_date: str,
    launches: "_Launches",
    container_name: str,
    backend: ContainerBackend,
    tags: dict[str, str],
) -> tuple[bool, str]:
    """
    Materialize a single partition once its turn has come, returning a
    (success, output_message) pair; container errors count as failure, not
    exceptions.
    """
    if not launches.my_turn():
        return False, "not started"

    session = f"cli{uuid.uuid4().hex[:12]}"
    cmd = build_materialization_command(
        backend,
        container_name,
        asset_name,
        partition_date,
        session=session,
        linked=True,
        tags=tags,
    )
    logger.debug(
        "dagster_backfill_partition_materialize_started",
        asset_name=asset_name,
        partition_date=partition_date,
    )

    try:
        returncode, output = launches.run(cmd)

        if returncode == 0:
            return True, f"Materialized {partition_date}"
        error_msg = _recorded_error(session) or _summarize_materialize_error(output)
        logger.warning(
            "dagster_backfill_partition_materialize_nonzero_exit",
            asset_name=asset_name,
            partition_date=partition_date,
            returncode=returncode,
        )
        return False, error_msg
    except FileNotFoundError:
        logger.error(
            "dagster_backfill_partition_materialize_binary_missing",
            asset_name=asset_name,
            partition_date=partition_date,
        )
        return False, "Container backend not found or container not running"
    except Exception as e:
        logger.error(
            "dagster_backfill_partition_materialize_failed",
            asset_name=asset_name,
            partition_date=partition_date,
            error=str(e),
            exc_info=True,
        )
        return False, str(e)


def _recorded_error(session: str) -> str | None:
    """The cause the partition's run recorded, and the command that shows that run."""
    root = journal.journal_root()
    if root is None:
        return None
    by_run: dict[str, list[dict[str, Any]]] = {}
    for event in journal.iter_events(root, session=session):
        if run_id := journal.event_run_id(event):
            by_run.setdefault(run_id, []).append(event)
    for run_id, events in by_run.items():
        cause = build_run_tree(run_id, events).cause()
        if cause is not None:
            kind = f"{cause.error_type}: " if cause.error_type else ""
            return f"{kind}{cause.message}\nphlo why {journal.short_run_id(run_id)}"
    return None


def _summarize_materialize_error(output: str) -> str:
    """Extract a concise root-cause line from Dagster materialization output."""
    if not output.strip():
        return "materialization failed"

    patterns = (
        r"dagster\.[\w.]+:\s*(?P<message>.+)",
        r"dagster_shared\.[\w.]+:\s*(?P<message>.+)",
        r"CheckError:\s*(?P<message>.+)",
        r"Error:\s*(?P<message>.+)",
    )
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if not stripped or stripped.startswith("{"):
            continue
        for pattern in patterns:
            match = re.search(pattern, stripped)
            if match:
                return match.group("message").strip()
        if "Traceback " in stripped or stripped.startswith("File "):
            continue
        if stripped.startswith(("WARNING:", "INFO:", "DEBUG:")):
            continue
        return stripped

    return output.strip().splitlines()[-1][:200]


def _save_backfill_state(
    asset_name: str,
    remaining_partitions: list[str],
    completed_partitions: list[str],
    in_flight_wap: dict[str, dict[str, str]] | None = None,
    emit_log: bool = False,
    wap_context: dict[str, str] | None = None,
    tags: dict[str, str] | None = None,
) -> None:
    """
    Persist backfill state (asset name, remaining/completed partitions, and
    any in-flight WAP runs) so an interrupted run can resume.
    """
    state_dir = BACKFILL_STATE_FILE.parent
    state_dir.mkdir(exist_ok=True)

    state = {
        "asset_name": asset_name,
        "remaining_partitions": remaining_partitions,
        "completed_partitions": completed_partitions,
        "in_flight_wap": in_flight_wap or {},
        "last_updated": datetime.now(UTC).isoformat(),
    }
    if wap_context:
        state["wap_context"] = wap_context
    if tags:
        # The days that a resume builds belong to the same backfill.
        state["tags"] = tags

    if emit_log:
        logger.info(
            "dagster_backfill_state_save_started",
            state_file=str(BACKFILL_STATE_FILE),
            asset_name=asset_name,
            remaining_partition_count=len(remaining_partitions),
            completed_partition_count=len(completed_partitions),
        )

    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=state_dir, delete=False
        ) as handle:
            temporary = Path(handle.name)
            try:
                handle.write(json.dumps(state, indent=2))
                handle.flush()
                os.fsync(handle.fileno())
                handle.close()
                temporary.replace(BACKFILL_STATE_FILE)
            finally:
                temporary.unlink(missing_ok=True)
        if emit_log:
            logger.info(
                "dagster_backfill_state_save_completed",
                state_file=str(BACKFILL_STATE_FILE),
                asset_name=asset_name,
                remaining_partition_count=len(remaining_partitions),
                completed_partition_count=len(completed_partitions),
            )
    except Exception as exc:
        logger.error(
            "dagster_backfill_state_save_failed",
            state_file=str(BACKFILL_STATE_FILE),
            asset_name=asset_name,
            remaining_partition_count=len(remaining_partitions),
            completed_partition_count=len(completed_partitions),
            error=str(exc),
            exc_info=True,
        )
        raise


def _remove_backfill_state() -> None:
    """Delete the persisted backfill state file if it exists; failures are
    logged and re-raised.
    """
    if not BACKFILL_STATE_FILE.exists():
        return
    logger.info(
        "dagster_backfill_state_remove_started",
        state_file=str(BACKFILL_STATE_FILE),
    )
    try:
        BACKFILL_STATE_FILE.unlink()
        logger.info(
            "dagster_backfill_state_remove_completed",
            state_file=str(BACKFILL_STATE_FILE),
        )
    except Exception as exc:
        logger.error(
            "dagster_backfill_state_remove_failed",
            state_file=str(BACKFILL_STATE_FILE),
            error=str(exc),
            exc_info=True,
        )
        raise


def _shorten(error: str, limit: int = 300) -> str:
    """The error cut to ``limit`` characters, keeping a closing ``phlo why`` line whole."""
    message, newline, command = error.rpartition("\n")
    if not command.startswith("phlo why "):
        message, newline, command = error, "", ""
    if len(message) > limit:
        message = message[:limit].rstrip() + "..."
    return f"{message}{newline}{command}"


def _display_backfill_results(results: dict[str, Any]) -> None:
    """
    Print backfill results as a summary table plus per-partition failures;
    exits non-zero when any partition failed.
    """
    successful = len(results["successful"])
    failed = len(results["failed"])
    total = results["total_partitions"]

    console.print("[bold blue]Backfill Results[/bold blue]\n")

    # Summary
    table = Table(show_header=False)
    table.add_row("[cyan]Asset[/cyan]", results["asset_name"])
    table.add_row(
        "[cyan]Status[/cyan]",
        "[green]✓ Success[/green]" if failed == 0 else "[yellow]⚠ Partial[/yellow]",
    )
    table.add_row("[cyan]Completed[/cyan]", f"[green]{successful}[/green]")
    table.add_row("[cyan]Failed[/cyan]", f"[red]{failed}[/red]" if failed > 0 else "0")
    table.add_row("[cyan]Total[/cyan]", str(total))

    console.print(table)

    # Show failures if any
    if results["failed"]:
        console.print("\n[bold yellow]Failed Partitions[/bold yellow]\n")
        fail_table = Table(show_header=True, header_style="bold")
        fail_table.add_column("Date", style="cyan")
        fail_table.add_column("Error", style="red")

        for item in results["failed"]:
            if isinstance(item, dict):
                date = item.get("date", "unknown")
                error = item.get("error", "unknown error")
            else:
                date = item
                error = "unknown"

            fail_table.add_row(date, Text(_shorten(error)))

        console.print(fail_table)

        console.print("\n[yellow]To resume, run: phlo backfill --resume[/yellow]")
        sys.exit(1)

    console.print("\n[green]✓ Backfill complete![/green]")
