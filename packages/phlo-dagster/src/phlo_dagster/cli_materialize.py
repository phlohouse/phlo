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
        phlo materialize dlt_orders --partition 2025-01-15,2025-01-16
        phlo materialize dlt_orders --partition-range 2025-01-15..2025-01-21 --keep-going
        phlo materialize --select "tag:bronze"
        phlo materialize dlt_orders --dry-run
        phlo materialize dlt_orders --no-contract-refresh

"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import tempfile
import time
import uuid
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace
from time import sleep as _sleep
from typing import Any

import click
from phlo.application.discovery import discover_capabilities
from phlo.cli.contract import PhloCommand
from phlo.cli.full_refresh import full_refresh_option, rebuild_words, refuse_full_refresh_of_a_day
from phlo.cli.infrastructure.container_backend import (
    ContainerBackend,
    select_project_container_backend,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.launcher_link import LAUNCHER_LINK_ENV, linked_process, run_linked
from phlo.cli.output import (
    command_failed_error,
    echo_forwarded_json,
    json_envelope,
    service_unavailable_error,
    user_error,
)
from phlo.cli.partitions import parse_partitions
from phlo.cli.starts_runs import starts_runs
from phlo.config.env import resolve_project_root
from phlo.config_schema import WapConfig
from phlo.infrastructure import load_wap_config
from phlo.logging import get_logger
from phlo.orchestrators.asset_selection import SelectionError, plan_full_refresh
from phlo.orchestrators.wap.context import WapPartitioning
from phlo.orchestrators.wap.launch import WapLaunchError, prepare_wap_launch
from phlo.plugins.compose.secret_env import display_command
from phlo.runs import journal, recorder
from phlo.runs.live import (
    LiveRunView,
    run_failure_lines,
    run_result_lines,
    with_service_activity,
)
from phlo.runs.tree import RunTree
from phlo.wap_approval import AWAITING_REASONS

from phlo_dagster.containers import find_dagster_container
from phlo_dagster.materialization_command import build_materialization_command
from phlo_dagster.operations import wait_for_dagster_http
from phlo_dagster.reload_code import load_changed_code
from phlo_dagster.settings import get_process_settings
from phlo_dagster.tagged_materialize import CANCELLED_EXIT_CODE, PARTITION_RESULT_PREFIX
from phlo_dagster.wap_endpoint import (
    in_stack_network,
    resolve_wap_access_token,
    resolve_wap_dagster_url,
)
from phlo_dagster.wap_launch import submit_wap_launch
from phlo_dagster.wap_selection import WapSelection, WapSelectionError, resolve_wap_selection
from phlo_dagster.wap_wait import WapOutcome, wait_for_wap_outcome

_EXCEPTION_LINE = re.compile(
    r"^(?:[A-Za-z_][\w.]*\.)?(?P<name>[A-Z]\w*(?:Error|Exception)): (?P<message>.+)"
)


def _readable_output(lines: list[str], limit: int = 8) -> list[str]:
    """The last human-readable lines of process output (structured lines dropped).

    A Python traceback is reduced to the error it ends with: its frames say
    where the failure happened inside a library, not what went wrong.
    """
    readable = [line.strip()[:240] for line in lines if line.strip()]
    readable = [line for line in readable if not line.startswith("{")]
    if any(line.startswith(("Traceback (most recent call last)", 'File "')) for line in readable):
        for line in reversed(readable):
            match = _EXCEPTION_LINE.match(line)
            if match:
                return [f"{match['name']}: {match['message']}"]
    return readable[-limit:]


def unknown_partition_hint(lines: list[str], selection: str) -> list[str] | None:
    """Explain a partition key the selected assets do not have."""
    match = re.search(r"containing the passed partition key `([^`]*)`", "\n".join(lines))
    if match is None:
        return None
    return [f"'{selection}' has no partition '{match.group(1)}'."]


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


def partition_outcomes(lines: Sequence[str], partitions: Sequence[str]) -> list[dict[str, str]]:
    """Each partition's outcome from the command's output, ``not_run`` when it never ran."""
    reported: dict[str, dict[str, str]] = {}
    for line in lines:
        _, marker, payload = line.partition(PARTITION_RESULT_PREFIX)
        if not marker:
            continue
        try:
            outcome = json.loads(payload)
        except ValueError:
            continue
        if isinstance(outcome, dict) and outcome.get("partition") in partitions:
            reported[outcome["partition"]] = {
                str(key): str(value) for key, value in outcome.items()
            }
    return [reported.get(key, {"partition": key, "status": "not_run"}) for key in partitions]


def partition_summary_lines(outcomes: Sequence[dict[str, str]]) -> list[str]:
    """One line per partition, for people."""
    words = {"success": "ok", "failure": "failed", "not_run": "not run"}
    lines = []
    for outcome in outcomes:
        line = f"  {outcome['partition']}  {words.get(outcome['status'], outcome['status'])}"
        if outcome.get("run_id"):
            line += f"  (phlo logs --run {journal.short_run_id(outcome['run_id'])})"
        lines.append(line)
    return lines


def _materialization_failure(
    trees: list[RunTree],
    output: list[str],
    selection: str,
    returncode: int,
    output_json: bool,
) -> click.ClickException:
    """The error for a failed materialization, from the best evidence there is."""
    # A run cut off by its container cannot say so itself; the services can.
    trees = with_service_activity(trees)
    if returncode == CANCELLED_EXIT_CODE:
        # tagged_materialize ends a run whose cancel it could not deliver with this code.
        run = f"phlo logs --run {journal.short_run_id(trees[-1].run_id)}" if trees else None
        return user_error("materialization was cancelled", run=run, reason_code="cancelled")
    failed = next((tree for tree in trees if tree.failed), None)
    if failed is not None:
        if not output_json:
            # The run recorded why it failed: say that, not the last line the
            # process happened to print.
            click.echo("")
            for line in run_failure_lines(failed):
                click.echo(line)
        return command_failed_error(
            "materialization",
            exit_code=returncode,
            run=f"phlo logs --run {journal.short_run_id(failed.run_id)}",
        )
    unknown = unknown_selection_hint(output, selection) or unknown_partition_hint(output, selection)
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
@click.option(
    "-p",
    "--partition",
    help="Partition date (YYYY-MM-DD), or several separated by commas, built in that order",
)
@click.option(
    "--partition-range",
    help="Build every daily partition from START to END, in order (START..END, both included)",
)
@click.option(
    "--keep-going",
    is_flag=True,
    help="With several partitions, carry on after a failed partition",
)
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
@full_refresh_option
@click.option("--dry-run", is_flag=True, help="Show command without executing")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@click.option("--environment", help="Configured WAP environment, otherwise default_environment.")
@click.option(
    "--wait",
    is_flag=True,
    help="With WAP, return only once the run is published, blocked or failed; "
    "exit non-zero unless it was published",
)
@click.option(
    "--timeout",
    type=click.FloatRange(min=1),
    help="With --wait, give up after this many seconds (default 3600)",
)
@starts_runs
def materialize(
    asset_name: str | None,
    partition: str | None,
    no_default_partition: bool,
    select: str | None,
    no_contract_refresh: bool,
    dry_run: bool,
    output_json: bool = False,
    environment: str | None = None,
    partition_range: str | None = None,
    keep_going: bool = False,
    wait: bool = False,
    timeout: float | None = None,
    full_refresh: bool = False,
) -> None:
    """Materialize Dagster assets via the configured container backend.

    Takes asset_name or select, not both; no_contract_refresh skips automatic schema
    contract refresh; dry_run prints the command without executing. When the
    selected asset is partitioned, an omitted --partition defaults to the
    latest complete day of the default daily partitioning (today's partition
    does not exist until the day ends), so ad-hoc runs never execute
    partitioned assets unpartitioned; pass --no-default-partition to opt out.
    full_refresh rebuilds whole tables, so it takes no partition.

    With WAP, the command returns once Dagster accepts the run; ``wait``
    returns once it is published, blocked or failed (exit zero only when
    published). Without WAP the command already returns when the run ended
    and its data is on the target, so ``wait`` changes nothing.

    Raises: SystemExit on command failure or when the container backend is
    not found.
    """
    if not asset_name and not select:
        raise click.UsageError("Provide ASSET_NAME or --select.")
    if asset_name and select:
        raise click.UsageError("Give ASSET_NAME or --select, not both.")
    if timeout is not None and not wait:
        raise click.UsageError("--timeout applies to --wait.")
    partitions = parse_partitions(partition, partition_range)
    refuse_full_refresh_of_a_day(full_refresh, partitions)
    if keep_going and len(partitions) < 2:
        raise click.UsageError("--keep-going needs several partitions.")
    partition = partitions[0] if len(partitions) == 1 else None
    partition_is_default = not (partitions or no_default_partition or full_refresh)
    if partition_is_default:
        from phlo_dagster.partition_keys import last_daily_partition_key

        partition = last_daily_partition_key()

    wap_config = load_wap_config()
    if wap_config.enabled:
        if no_contract_refresh:
            raise click.UsageError(
                "WAP is enabled in phlo.yaml: its runs refresh contracts only when "
                "PHLO_AUTO_REFRESH_CONTRACTS is set, so --no-contract-refresh does nothing."
            )
        if len(partitions) > 1:
            raise click.UsageError(
                "WAP is enabled in phlo.yaml: materialize one partition per call, "
                "or use phlo backfill for several."
            )
        _materialize_wap(
            wap_config,
            WapTarget(
                selection=select or _dagster_asset_path(asset_name or ""),
                is_select=bool(select),
                partition=partition,
                partition_is_default=partition_is_default,
                wait=wait,
                timeout=timeout,
                full_refresh=full_refresh,
            ),
            dry_run,
            output_json,
            environment,
        )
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
        partitions=partitions if len(partitions) > 1 else (),
        keep_going=keep_going,
        full_refresh=full_refresh,
    )


def _run_streaming(
    cmd: list[str], session: str, output_json: bool, logger: Any
) -> tuple[int, list[RunTree], list[str], list[str]]:
    """Run the materialize command while the live view follows its runs.

    Returns its exit code, the run trees, its last lines of output and the
    per-partition result lines it printed. Ctrl-C here cancels the run there.
    """
    recent_output: deque[str] = deque(maxlen=20)
    partition_lines: list[str] = []
    with linked_process(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        recorder.ensure_running()
        live = LiveRunView(session, quiet=output_json)
        live.start()
        if process.stdout:
            for line in process.stdout:
                message = line.rstrip()
                if message.startswith(PARTITION_RESULT_PREFIX):
                    partition_lines.append(message)
                elif message:
                    recent_output.append(message)
                    logger.debug(
                        "dagster_materialize_process_output",
                        source="dagster",
                        line=message,
                    )
    return process.returncode, live.finish(), list(recent_output), partition_lines


def _report_partitions(
    outcomes: list[dict[str, str]],
    trees: list[RunTree],
    output: list[str],
    selection: str,
    returncode: int,
    output_json: bool,
) -> None:
    """Report a several-partition materialization, one outcome per partition."""
    failed = [item["partition"] for item in outcomes if item["status"] != "success"]
    succeeded = returncode == 0 and not failed
    if output_json:
        by_run = {tree.run_id: tree for tree in trees}
        reported: list[dict[str, Any]] = []
        for item in outcomes:
            tree = by_run.get(item.get("run_id", ""))
            cause = tree.cause() if tree is not None and tree.failed else None
            # The run's own record says why it failed; the process only says that it did.
            reported.append({**item, "cause": cause.to_dict()} if cause else dict(item))
        cancelled = returncode == CANCELLED_EXIT_CODE
        if succeeded:
            status, reason = "success", "materialization_completed"
        elif cancelled:
            status, reason = "cancelled", "cancelled"
        else:
            status, reason = "error", "materialization_failed"
        click.echo(
            json_envelope(
                data={"selection": selection, "partitions": reported, "returncode": returncode},
                status=status,
                reason_code=reason,
                errors=() if succeeded else [f"Not materialized: {', '.join(failed)}"],
            )
        )
        if not succeeded:
            raise click.exceptions.Exit(1)
        return
    # Each run already printed its live lines; one line per partition sums them up.
    click.echo("\nPartitions:")
    for line in partition_summary_lines(outcomes):
        click.echo(line)
    if succeeded:
        click.echo(f"\nSuccessfully materialized {selection} for {len(outcomes)} partitions")
        return
    raise _materialization_failure(trees, output, selection, returncode or 1, output_json)


def _dagster_asset_path(asset_name: str) -> str:
    """Return a Phlo asset key (``group.name``) in Dagster's ``group/name`` form.

    Phlo turns dots in asset keys into key path components, and the run output
    prints keys with dots, so the name a user copies from it must resolve.
    """
    if "/" in asset_name:
        return asset_name
    return asset_name.replace(".", "/")


@dataclass(frozen=True)
class WapTarget:
    """What one WAP ``phlo materialize`` builds: a selection and its partition.

    ``selection`` is an asset name or, with ``is_select``, a ``--select``
    expression; ``partition_is_default`` marks a partition the CLI chose
    (the latest complete day), dropped when no selected asset is partitioned.
    ``wait`` follows the run until it is published, blocked or failed, for at
    most ``timeout`` seconds (an hour by default). ``full_refresh`` rebuilds
    whole tables, without a partition.
    """

    selection: str
    is_select: bool = False
    partition: str | None = None
    partition_is_default: bool = False
    wait: bool = False
    timeout: float | None = None
    full_refresh: bool = False


def _resolve_wap_target(
    wap_config: WapConfig,
    target: WapTarget,
    *,
    dagster_url: str,
    access_token: str | None,
    location: str | None,
) -> tuple[WapSelection, str | None]:
    """The concrete assets and partition one WAP launch will seal."""
    try:
        resolved = asyncio.run(
            resolve_wap_selection(
                dagster_url=dagster_url,
                selection=target.selection,
                job_name=wap_config.job_name,
                location=location,
                repository=wap_config.repository_name,
                access_token=access_token,
            )
        )
    except WapSelectionError as exc:
        raise click.ClickException(str(exc)) from exc
    partition = target.partition
    if not resolved.partitioned and partition is not None:
        if not target.partition_is_default:
            raise click.ClickException(
                f"{target.selection} is not partitioned; run it without --partition."
            )
        partition = None
    if target.full_refresh:
        # The run builds whole tables, so nothing in it is one partition's.
        return replace(resolved, partitioned_keys=()), None
    if resolved.partitioned and partition is None:
        # Refused before a branch exists: Dagster would reject the run, or
        # build a partitioned asset without a partition.
        raise click.ClickException(
            f"{target.selection} includes partitioned assets "
            f"({', '.join(resolved.partitioned_keys)}); pass --partition."
        )
    return resolved, partition


def _prepare_in_line(
    logical_run_id: str,
    environment: str | None,
    keys: Sequence[str],
    partitioning: WapPartitioning,
    *,
    timeout_seconds: float,
    output_json: bool,
) -> Any:
    """Prepare the launch once earlier WAP runs of the same assets have settled.

    Two runs that write the same table cannot both publish, so a run of an
    asset that a schedule, watch or person is still running waits for it and
    stages on what it published (``phlo.orchestrators.wap.serial``).
    """
    from phlo.orchestrators.wap.serial import WaitInLineTimeout, waiting_in_line

    def announce(blockers: list[str]) -> None:
        click.echo(
            f"Waiting for earlier WAP runs of {', '.join(keys)} to settle: {', '.join(blockers)}",
            err=output_json,
        )

    try:
        with waiting_in_line(
            logical_run_id, keys, timeout_seconds=timeout_seconds, on_wait=announce
        ):
            return prepare_wap_launch(
                logical_run_id=logical_run_id,
                environment=environment,
                asset_selection=list(keys),
                partitioning=partitioning,
            )
    except WaitInLineTimeout as exc:
        raise click.ClickException(f"{exc}. Nothing was launched.") from exc


def _full_refresh_tags(resolved: WapSelection, output_json: bool) -> dict[str, str]:
    """The tags that make the run a rebuild of every selected asset."""
    try:
        tags = plan_full_refresh(resolved.keys, resolved.refreshable_keys)
    except SelectionError as exc:
        raise click.ClickException(f"{exc}. Nothing was launched.") from exc
    if not output_json:
        click.echo(f"Rebuilding from scratch: {', '.join(resolved.keys)}")
    return tags


def _materialize_wap(
    wap_config: WapConfig,
    target: WapTarget,
    dry_run: bool,
    output_json: bool,
    environment: str | None = None,
) -> None:
    from phlo.orchestrators.wap.context import select_wap_target

    try:
        select_wap_target(environment)
    except ValueError as exc:
        raise click.ClickException(
            f"{exc}. Write-audit-publish publishes to one of them: "
            "see `environments` in the configuration reference."
        ) from exc
    if not wap_config.dagster_url and not in_stack_network():
        # A launch binds the catalog and engine routes it sees, and the run and
        # its promotion check them from inside the stack: launch from there too.
        _materialize_wap_in_stack(target, dry_run, output_json, environment)
        return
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
                        "selection": target.selection,
                        "asset_name": target.selection,
                        "partition": target.partition,
                        "full_refresh": target.full_refresh,
                        "dagster_url": dagster_url,
                        "mode": "wap",
                    },
                    status="planned",
                    reason_code="materialization_planned",
                )
            )
            return
        if target.full_refresh:
            click.echo(rebuild_words(target.selection))
        click.echo(
            "WAP dry run - would launch "
            f"{target.selection} with logical run ID {logical_run_id} through {dagster_url}"
        )
        return

    # The webserver can accept the container-health signal before its
    # GraphQL route serves; a single launch attempt against the warming
    # server fails as ambiguous. Wait for HTTP first.
    asyncio.run(wait_for_dagster_http(dagster_url))
    load_changed_code(resolve_project_root())
    discover_capabilities()
    # The selected environment always routes to the configured WAP location.
    location = wap_config.repository_location_name
    resolved, partition = _resolve_wap_target(
        wap_config,
        target,
        dagster_url=dagster_url,
        access_token=access_token,
        location=location,
    )
    refresh_tags = _full_refresh_tags(resolved, output_json) if target.full_refresh else {}
    wap_launch = _prepare_in_line(
        logical_run_id,
        environment,
        resolved.keys,
        WapPartitioning(partition, resolved.partitioned_keys),
        timeout_seconds=target.timeout or DEFAULT_WAIT_TIMEOUT_SECONDS,
        output_json=output_json,
    )
    try:
        run_id = asyncio.run(
            submit_wap_launch(
                wap_launch,
                config=wap_config,
                dagster_url=dagster_url,
                asset_key_path=resolved.keys[0],
                access_token=access_token,
                partition_key=partition,
                extra_tags={**_launched_by_tags(), **refresh_tags},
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

    launched = {
        "selection": target.selection,
        "asset_name": target.selection,
        "assets": list(resolved.keys),
        "partitioned_assets": list(resolved.partitioned_keys),
        "partition": partition,
        "logical_run_id": logical_run_id,
        "run_id": run_id,
        "branch": wap_launch.branch,
    }
    what = (
        target.selection
        if resolved.keys == (target.selection,)
        else f"{target.selection} ({len(resolved.keys)} assets: {', '.join(resolved.keys)})"
    )
    rebuilt = len(resolved.keys) - len(resolved.partitioned_keys)
    if partition is not None and rebuilt:
        what += f" [partition {partition}; {rebuilt} unpartitioned rebuilt whole]"
    if not target.wait:
        if output_json:
            click.echo(
                json_envelope(
                    data=launched, status="submitted", reason_code="materialization_submitted"
                )
            )
            return
        click.echo(
            f"Launched WAP materialization for {what} on {wap_launch.branch} "
            f"(logical run {logical_run_id}, Dagster run {run_id})"
        )
        return
    if not output_json:
        click.echo(
            f"Launched WAP materialization for {what} on {wap_launch.branch} "
            f"(logical run {logical_run_id}, Dagster run {run_id}); waiting for publication..."
        )
    outcome = wait_for_wap_outcome(
        logical_run_id=logical_run_id,
        run_id=run_id,
        dagster_url=dagster_url,
        access_token=access_token,
        timeout_seconds=target.timeout or DEFAULT_WAIT_TIMEOUT_SECONDS,
    )
    _report_wap_outcome(outcome, launched, what, output_json)


DEFAULT_WAIT_TIMEOUT_SECONDS = 3600.0


def _report_wap_outcome(
    outcome: WapOutcome, launched: dict[str, Any], what: str, output_json: bool
) -> None:
    """Say how a waited-on WAP run ended; exit non-zero unless it was published."""
    if output_json:
        click.echo(
            json_envelope(
                data={**launched, "publication": outcome.to_dict()},
                status="success" if outcome.published else "error",
                reason_code="materialization_published"
                if outcome.published
                else outcome.reason_code,
                errors=()
                if outcome.published
                else [f"Not published: {outcome.reason_code}"]
                + ([outcome.message] if outcome.message else []),
            )
        )
        if not outcome.published:
            raise click.exceptions.Exit(1)
        return
    if outcome.published:
        click.echo(
            f"Published {what} to {outcome.target_ref or 'the target'}"
            + (f" at {outcome.commit_hash}" if outcome.commit_hash else "")
        )
        return
    details = [f"Reason: {outcome.reason_code} (run status {outcome.status})"]
    if outcome.message:
        details.append(outcome.message)
    if outcome.reason_code in AWAITING_REASONS:
        # Nothing failed: the audited data waits for a person's decision.
        changed = (
            " again: it changed since it was approved" if "stale" in outcome.reason_code else ""
        )
        raise user_error(
            f"{what} passed its checks and is waiting for approval{changed}, "
            "so it is not published yet.",
            details=[f"Turn it down with: phlo wap reject {outcome.logical_run_id} --reason '...'"],
            run=f"phlo wap approve {outcome.logical_run_id}",
            reason_code=outcome.reason_code,
        )
    raise command_failed_error(
        "WAP publication",
        exit_code=1,
        details=details,
        run=f"phlo logs --run {journal.short_run_id(outcome.run_id)}",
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
    partitions: Sequence[str] = (),
    keep_going: bool = False,
    full_refresh: bool = False,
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
            partitions=partitions,
            keep_going=keep_going,
            full_refresh=full_refresh,
            linked=not dry_run,
        )

        if dry_run:
            if output_json:
                click.echo(
                    json_envelope(
                        data={
                            "selection": effective_selection,
                            "partition": partition,
                            **({"partitions": list(partitions)} if partitions else {}),
                            "full_refresh": full_refresh,
                            "argv": cmd,
                        },
                        status="planned",
                        reason_code="materialization_planned",
                    )
                )
                return
            if full_refresh:
                click.echo(rebuild_words(effective_selection))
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
            doing = "Rebuilding from scratch:" if full_refresh else "Materializing"
            click.echo(f"{doing} {effective_selection}...\n")

        returncode, trees, recent_output, partition_lines = _run_streaming(
            cmd, session, output_json, logger
        )
        if partitions:
            _report_partitions(
                partition_outcomes(partition_lines, partitions),
                trees,
                recent_output,
                effective_selection,
                returncode,
                output_json,
            )
            return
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
                trees, recent_output, effective_selection, returncode, output_json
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
    except click.exceptions.Exit:
        # A finished command's exit code (click's Exit is a RuntimeError).
        raise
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


# The project bind mount is the one directory both the host and the launcher
# in the container persist to, so the launcher keeps its journal there.
_IN_STACK_JOURNAL_DIR = "/app/.phlo/operations-journal"


def in_stack_phlo_command(
    backend: ContainerBackend, container_name: str, command: list[str]
) -> list[str]:
    """Run a ``phlo`` command in the Dagster container, as the host user on Linux.

    WAP launches bind the catalog and engine routes they see, and the run and
    its promotion check them from inside the stack, so launchers run there.
    """
    import platform

    from phlo.cli.infrastructure.container_backend import container_host_identity
    from phlo.plugins.compose.secret_env import with_secret_env

    from phlo_dagster.materialization_command import launched_by

    env = {
        "PHLO_PROJECT_PATH": "/app",
        "PHLO_OPERATIONS_JOURNAL_DIR": _IN_STACK_JOURNAL_DIR,
        # Ctrl-C here must stop the launcher in the container too.
        LAUNCHER_LINK_ENV: "1",
    }
    if user := launched_by():
        env["PHLO_LAUNCHED_BY"] = user
    return backend.container_exec_cmd(
        container_name=container_name,
        user=":".join(map(str, container_host_identity(backend.name)))
        if platform.system() == "Linux"
        else None,
        env=env,
        workdir="/app",
        command=with_secret_env(command),
        interactive=True,
    )


def launches_wap_in_stack(wap_config: WapConfig) -> bool:
    """Whether a WAP launch from this process must run in the Dagster container."""
    return (
        bool(getattr(wap_config, "enabled", False))
        and not getattr(wap_config, "dagster_url", None)
        and not in_stack_network()
    )


def run_in_stack(command: list[str], *, dry_run: bool = False) -> None:
    """Run ``command`` in the project's Dagster container; exit with its code."""
    backend = select_project_container_backend()
    container_name = find_dagster_container(get_project_name())
    if not dry_run:
        wait_for_dagster_runtime(container_name, backend=backend)
    _run_forwarded(in_stack_phlo_command(backend, container_name, command), command)


def _run_forwarded(cmd: list[str], command: list[str]) -> None:
    """Run a forwarded command; its ``--json`` result becomes this command's result."""
    if "--json" not in command:
        returncode = run_linked(cmd).returncode
    else:
        # The JSON contract reads this command's output, not the child's
        # file descriptor, so the child's result is echoed through it.
        # stderr goes to a file: run_linked can pipe only one stream, and a
        # failed child's error document is its last stderr line.
        with tempfile.TemporaryFile(mode="w+") as stderr:
            result = run_linked(cmd, stdout=subprocess.PIPE, stderr=stderr, text=True)
            stderr.seek(0)
            errors = stderr.read()
        returncode = result.returncode
        echo_forwarded_json(result.stdout or "", errors)
    if returncode:
        raise click.exceptions.Exit(returncode)


def wap_in_stack_command(
    backend: ContainerBackend,
    container_name: str,
    target: WapTarget,
    *,
    dry_run: bool,
    output_json: bool,
    environment: str | None,
) -> list[str]:
    """Run the same WAP launch with the launcher in the Dagster container."""
    command = ["phlo", "materialize"]
    command.extend(["--select", target.selection] if target.is_select else [target.selection])
    if target.partition and not target.partition_is_default:
        command.extend(["--partition", target.partition])
    elif not target.partition and not target.full_refresh:
        command.append("--no-default-partition")
    if target.full_refresh:
        command.append("--full-refresh")
    if environment:
        command.extend(["--environment", environment])
    if target.wait:
        command.append("--wait")
    if target.timeout is not None:
        command.extend(["--timeout", f"{target.timeout:g}"])
    if dry_run:
        command.append("--dry-run")
    if output_json:
        command.append("--json")
    return in_stack_phlo_command(backend, container_name, command)


def _materialize_wap_in_stack(
    target: WapTarget,
    dry_run: bool,
    output_json: bool,
    environment: str | None,
) -> None:
    backend = select_project_container_backend()
    container_name = find_dagster_container(get_project_name())
    if not dry_run:
        wait_for_dagster_runtime(container_name, backend=backend)
    cmd = wap_in_stack_command(
        backend,
        container_name,
        target,
        dry_run=dry_run,
        output_json=output_json,
        environment=environment,
    )
    _run_forwarded(cmd, cmd)


def _launched_by_tags() -> dict[str, str]:
    """Record who ran ``phlo materialize``, for the commit that publishes the run."""
    from phlo_dagster.materialization_command import PHLO_LAUNCHED_BY_TAG, launched_by

    user = launched_by()
    return {PHLO_LAUNCHED_BY_TAG: user} if user else {}
