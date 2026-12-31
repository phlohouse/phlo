"""The command ``phlo backfill`` for orchestrators that build several partitions in one launch.

The command chooses the days, remembers which are still to build and carries on
from there with ``--resume``. How the days are built is the orchestrator's own
``phlo run``, which it passes in as ``build``.
"""

from __future__ import annotations

import json
import os
import signal
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

import click

from phlo.cli import show
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope, user_error
from phlo.cli.partitions import parse_partitions
from phlo.cli.starts_runs import starts_runs

STATE_FILE = Path(".phlo") / "backfill_state.json"


@dataclass(frozen=True, slots=True)
class Backfill:
    """One backfill, for the orchestrator to run."""

    selection: str
    partitions: list[str]
    timeout: float | None
    dry_run: bool
    output_json: bool
    # Keeps what is left for ``--resume``. An orchestrator that ends the process
    # when it is stopped, and does not return, calls it first.
    keep: Callable[[], None] = lambda: None
    # What marks each run as part of this backfill (``phlo.orchestrators.backfills``).
    # Days that are resumed carry the marks of the backfill they were left by.
    tags: dict[str, str] = field(default_factory=dict)
    # How many days may read their source at the same time.
    parallel: int = 1


# Runs the days, carrying on after a failed one. Returns the exit code and the
# state of every run it started: its partition (None for assets without one)
# and whether it succeeded.
type BuildPartitions = Callable[[Backfill, list[tuple[str | None, bool]]], int]


def stopped_elsewhere() -> None:
    """End this command as Ctrl-C does, once someone stopped its backfill in Observatory."""
    show.warning("This load was stopped in Observatory.")
    os.kill(os.getpid(), signal.SIGINT)


def refuse_timeout_without_wap(timeout: float | None) -> None:
    """Without write-audit-publish nothing waits for a publication, so a limit on it says nothing."""
    from phlo.config.project import load_wap_config

    if timeout is not None and not load_wap_config().enabled:
        raise click.UsageError(
            "--timeout limits the wait for publication, so it requires WAP to be enabled. "
            "To limit how long an asset may run, set max_runtime_seconds on it."
        )


def days_to_build(
    start_date: str | None, end_date: str | None, partitions: str | None
) -> list[str]:
    """The days asked for; a range without an end runs to the latest complete day."""
    if partitions and (start_date or end_date):
        raise click.UsageError("Pass --partitions or a date range, not both.")
    if partitions:
        days = parse_partitions(partitions, None)
        for day in days:
            try:
                known = date.fromisoformat(day).isoformat() == day
            except ValueError:
                known = False
            if not known:
                raise click.UsageError(f"--partitions: {day!r} is not a day written YYYY-MM-DD.")
        return days
    if not start_date:
        raise user_error(
            "Pass --start-date, or --partitions.", reason_code="missing_input", exit_code=2
        )
    if end_date is None:
        from phlo.orchestrators.partition_keys import last_daily_partition_key

        end_date = last_daily_partition_key()
        if end_date is None:  # no day has ended yet
            return []
    try:
        first, last = date.fromisoformat(start_date), date.fromisoformat(end_date)
    except ValueError:
        raise click.UsageError("Write --start-date and --end-date as YYYY-MM-DD.") from None
    if first > last:
        raise click.UsageError(f"--start-date {first} is after {last}, the last day to build.")
    return parse_partitions(None, f"{first}..{last}")


def still_to_build(asked: list[str], runs: Iterable[tuple[str | None, bool]]) -> list[str]:
    """The days of ``asked`` that ``runs`` did not all build.

    When only assets without partitions failed, they are built again with the
    newest day: they read every day, and a backfill always names at least one.
    """
    outcomes = list(runs)
    failed = {day for day, ok in outcomes if not ok}
    built = {day for day, ok in outcomes if ok} - failed
    left = [day for day in asked if day not in built]
    return left or (asked[-1:] if None in failed else [])


def _saved(path: Path) -> tuple[str, list[str], dict[str, str], int]:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        return (
            str(state["asset_name"]),
            [str(day) for day in state["remaining_partitions"]],
            {str(name): str(value) for name, value in state["tags"].items()},
            int(state.get("parallel", 1)),
        )
    except FileNotFoundError:
        raise user_error(
            "No backfill was left unfinished, so there is nothing to resume.",
            reason_code="backfill_state_missing",
        ) from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise user_error(
            f"Could not read the backfill state in {path}.",
            reason_code="backfill_state_unreadable",
        ) from exc


def _save(path: Path, request: Backfill, left: list[str]) -> None:
    if not left:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {
        "asset_name": request.selection,
        "completed_partitions": [day for day in request.partitions if day not in left],
        "remaining_partitions": left,
        "tags": request.tags,
        "parallel": request.parallel,
    }
    # A crash while writing leaves the older file whole.
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    draft.replace(path)


def _parallel_option(offered: bool) -> Callable[[Callable[..., None]], Callable[..., None]]:
    if not offered:
        return lambda command: command
    return click.option(
        "--parallel",
        type=click.IntRange(min=1),
        help="Days to read from the source at the same time (default 1). They are still "
        "written one at a time, oldest first",
    )


def backfill_command(
    build: BuildPartitions,
    *,
    forward: Callable[[click.Context], bool] | None = None,
    timeout_needs_wap: bool = False,
    fetches_ahead: bool = False,
) -> click.Command:
    """The ``phlo backfill`` command that builds days with ``build``.

    ``forward`` runs the command somewhere else (a container that holds the
    orchestrator) and returns true when it did. With ``timeout_needs_wap``,
    ``--timeout`` limits only the wait for a publication, and is refused where
    nothing is published. ``fetches_ahead`` offers ``--parallel``, for an
    orchestrator that can read the sources of several days at once.
    """

    @click.command(
        "backfill", cls=PhloCommand, help="Build assets for every day in a range, oldest first."
    )
    @click.argument("asset_name", required=False)
    @click.option("--start-date", help="First day to build (YYYY-MM-DD)")
    @click.option(
        "--end-date", help="Last day to build (YYYY-MM-DD); the latest complete day if left out"
    )
    @click.option("--partitions", help="Days to build instead of a range, separated by commas")
    @click.option(
        "--select",
        help="Assets to build: keys, key+ (and downstream), +key (and upstream), "
        "group:, kind:, tag:k=v",
    )
    @click.option("--resume", is_flag=True, help="Build the days the last backfill did not")
    @click.option(
        "--timeout",
        type=click.FloatRange(min=1),
        help="With write-audit-publish, seconds to wait until the data is live",
    )
    @_parallel_option(fetches_ahead)
    @click.option("--dry-run", is_flag=True, help="Show what would run without running it")
    @click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
    @click.pass_context
    @starts_runs
    def backfill(
        ctx: click.Context,
        asset_name: str | None,
        start_date: str | None,
        end_date: str | None,
        partitions: str | None,
        select: str | None,
        resume: bool,
        timeout: float | None,
        dry_run: bool,
        output_json: bool,
        parallel: int | None = None,
    ) -> None:
        """Build the days in one launch, and remember the ones that failed."""
        from phlo.config.env import resolve_project_root
        from phlo.orchestrators.backfills import backfill_tags
        from phlo.orchestrators.wap.launch import wap_lifecycle_lock

        if forward is not None and forward(ctx):
            return
        if timeout_needs_wap:
            refuse_timeout_without_wap(timeout)
        path = resolve_project_root(None) / STATE_FILE
        if resume:
            if asset_name or select or start_date or end_date or partitions:
                raise click.UsageError("--resume carries on with the last backfill; pass it alone.")
            selection, days, tags, before = _saved(path)
            parallel = parallel or before
        else:
            if select and asset_name:
                raise click.UsageError("Give ASSET_NAME or --select, not both.")
            selection = select or asset_name or ""
            if not selection:
                raise click.UsageError("Provide ASSET_NAME or --select.")
            days = days_to_build(start_date, end_date, partitions)
            tags = backfill_tags(days)
        if not days:
            if output_json:
                show.raw(json_envelope(data={"partitions": []}, reason_code="no_partitions"))
            else:
                show.done("Every day is built already")
            return
        request = Backfill(
            selection, days, timeout, dry_run, output_json, tags=tags, parallel=parallel or 1
        )
        if dry_run:
            ctx.exit(build(request, []))
        try:
            with wap_lifecycle_lock(path, blocking=False):
                code, left = _build_days(build, request, path, resumed=resume)
        except BlockingIOError as exc:
            raise click.ClickException(
                "Another backfill of this project is still running."
            ) from exc
        if left:
            show.line(f"\n{_left_words(left, days)}", err=True)
            show.what_next(
                [("phlo backfill --resume", "build them once the cause is gone")], err=True
            )
        ctx.exit(code)

    return backfill


def _left_words(left: list[str], asked: list[str]) -> str:
    return f"{len(left)} of {show.count(len(asked), 'day')} are still to build."


def _build_days(
    build: BuildPartitions, request: Backfill, path: Path, *, resumed: bool
) -> tuple[int, list[str]]:
    """Build the days; what is left is on disk however this ends."""
    from phlo.orchestrators.backfill_stops import stoppable
    from phlo.orchestrators.backfills import BACKFILL_TAG

    runs: list[tuple[str | None, bool]] = []
    _save(path, request, request.partitions)

    def keep() -> None:
        left = still_to_build(request.partitions, runs)
        _save(path, request, left)
        if left:
            words = _left_words(left, request.partitions)
            show.line(f"\n{words}", err=True)
            show.what_next([("phlo backfill --resume", "build them")], err=True)

    try:
        with stoppable(
            path.parent.parent,
            request.tags.get(BACKFILL_TAG),
            resumed=resumed,
            interrupt=stopped_elsewhere,
        ):
            code = build(replace(request, keep=keep), runs)
    except KeyboardInterrupt:
        keep()
        raise
    finally:
        left = still_to_build(request.partitions, runs)
        _save(path, request, left)
    return code, left
