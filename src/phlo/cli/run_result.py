"""What ``phlo run`` and ``phlo backfill`` say at the end, on every orchestrator."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from phlo.cli import show
from phlo.cli.full_refresh import rebuild_words
from phlo.runs import journal, services
from phlo.runs.index import RunRecord, record_of
from phlo.runs.tree import Cause

#: Partitions up to this many are named one by one.
_NAMED = 3
#: An error that adds more lines than this shows only its first one.
_ADDED = 8
#: The selection that takes in every asset.
_ALL = "*"


def running(selection: str | None) -> str:
    """What the command does while it runs a selection."""
    return "Running all assets" if selection == _ALL else f"Running {selection or 'assets'}"


def _run_of(selection: str) -> str:
    return "The run of all assets" if selection == _ALL else selection


def say_ran(
    selection: str,
    *,
    assets: int = 1,
    partitions: Sequence[str] = (),
    rows: int | None = None,
    checks: Sequence[bool] = (),
    failed: Sequence[str] = (),
    live: str | None = None,
    run_id: str | None = None,
) -> None:
    """The result of runs that worked. ``failed`` names each check that failed and blocked nothing."""
    show.done(
        f"{'All assets' if selection == _ALL else selection} {'ran' if rows is None else 'loaded'}",
        {
            "Assets": f"{assets:,}" if assets > 1 else None,
            "Partitions" if len(partitions) > 1 else "Partition": days(partitions),
            "Rows": None if rows is None else f"{rows:,}",
            "Checks": _checks(checks),
            "Failed": "\n".join(failed),
            "Live": live,
        },
        next=[
            ("phlo query --tables", "look at the data"),
            *(
                [(f"phlo logs --run {journal.short_run_id(run_id)}", "see each step")]
                if run_id
                else []
            ),
        ],
    )


def say_recorded(
    selection: str,
    records: Sequence[RunRecord],
    *,
    partitions: Sequence[str] = (),
    live: str | None = None,
) -> None:
    """The result of runs that worked, with what they wrote and checked as they recorded it."""
    tables = [table for record in records for table in record.tables]
    rows = [table.rows for table in tables if table.rows is not None]
    say_ran(
        selection,
        assets=len({table.asset for table in tables}),
        partitions=partitions,
        rows=sum(rows) if rows else None,
        checks=[passed for table in tables for passed in table.checks.values()],
        failed=[
            f"{name} of {table.asset}"
            for table in tables
            for name, passed in table.checks.items()
            if not passed
        ],
        live=live,
        run_id=records[0].run_id if len(records) == 1 else None,
    )


def recorded(run_ids: Iterable[str]) -> list[RunRecord]:
    """What the project's journal has of these runs. Nothing when it keeps none."""
    root = journal.journal_root()
    if root is None:
        return []
    now = datetime.now(UTC)
    found = ((run_id, journal.run_events(root, run_id)) for run_id in run_ids)
    return [record_of(run_id, events, now) for run_id, events in found if events]


def say_plan(
    selection: str, facts: show.Facts, *, full_refresh: bool, command: str | None = None
) -> None:
    """What a dry run would start. It changed nothing."""
    show.heading(f"This would {'rebuild' if full_refresh else 'run'} {selection}")
    if full_refresh:
        show.line(rebuild_words(selection))
    show.line()
    show.facts(facts)
    if command:
        show.line("\nWith this command:\n")
        show.raw(command)
    show.note("\nNothing ran: this only looked.")


def days(keys: Sequence[str]) -> str | None:
    """Partitions in words: each of a few, or how many and from when to when."""
    if len(keys) <= _NAMED:
        return ", ".join(sorted(keys)) or None
    return f"{len(keys):,}, {min(keys)} to {max(keys)}"


def _checks(checks: Sequence[bool]) -> str | None:
    if not checks:
        return None
    failed = len(checks) - sum(checks)
    return f"{sum(checks):,} passed" + (
        f", {failed:,} failed and blocked nothing" if failed else ""
    )


def say_failed(
    selection: str,
    why: Iterable[str],
    *,
    run_ids: Sequence[str] = (),
    asset: str | None = None,
    partitions: Sequence[str] = (),
    finished: Sequence[str] = (),
) -> None:
    """The result of runs that failed: each reason once, and where it was raised if that is known."""
    causes = [cause for run_id in run_ids[:1] if (cause := _cause(run_id, asset))]
    why = [_in_short(text) for text in why if text]
    if len(why) <= 1 and causes:
        why = [_in_short(words) for words in causes[0].words()] if causes[0].message else why
    step = asset or (causes[0].step if causes else None)
    show.failed(
        f"{_run_of(selection)} failed",
        {
            "Finished": days(finished),
            "Not finished": days(partitions),
            "Cause": "\n".join(_reasons(why)) or None,
            "Where": _where(causes[0]) if causes else None,
        },
        next=[
            *([(f"phlo why {step}", "see what changed since it last worked")] if step else []),
            *(
                (f"phlo logs --run {journal.short_run_id(run_id)}", "see each step")
                for run_id in run_ids[:3]
            ),
        ],
    )


def say_not_live(
    selection: str,
    run: str,
    reason: str,
    *,
    message: str | None = None,
    status: str | None = None,
    run_id: str | None = None,
) -> None:
    """The result of a run that was to put its data live and did not."""
    if reason.startswith("approval"):
        # Nothing failed: the checked data waits for a person's decision.
        again = " again, as it changed since" if "stale" in reason else ""
        show.attention(
            f"{_run_of(selection)} waits for approval{again}",
            {"Checks": "passed; the data is not live yet", "Why": message},
            next=[
                (f"phlo wap approve {run}", "put it live"),
                (f"phlo wap reject {run} --reason '...'", "turn it down"),
            ],
            err=True,
        )
        return
    if work := show.current():
        work.failed()
    cause = _cause(run_id, None) if run_id else None
    words = "\n".join(_in_short(words) for words in cause.words()) if cause else None
    show.failed(
        f"{_run_of(selection)} did not go live",
        {
            "Cause": words or message or reason + (f", with the run {status}" if status else ""),
            "Where": _where(cause) if cause else None,
            "Report": f".phlo/wap-reports/{run}.json",
        },
        next=[
            *(
                [(f"phlo why {cause.step}", "see what changed since it last worked")]
                if cause and cause.step
                else []
            ),
            *(
                [(f"phlo logs --run {journal.short_run_id(run_id)}", "see each step")]
                if run_id
                else []
            ),
            *([] if cause else [("phlo wap list", "see what waits")]),
        ],
    )


def _in_short(text: str) -> str:
    """An error with the few lines it adds, such as rows that failed. A tool's long output is not."""
    # What follows an empty line is advice, which the next commands give.
    first, *more = text.strip().partition("\n\n")[0].splitlines()
    return "\n".join([first, *more]) if len(more) <= _ADDED else first


def _reasons(why: Iterable[str]) -> list[str]:
    """Each reason, and after those that share it why a retry was no use."""
    lines: list[str] = []
    for text in why:
        said, _, refused = text.partition(" (not retried: ")
        note = f"not retried: {refused.removesuffix(')')}" if refused else None
        if note and lines and lines[-1] == note:
            lines.pop()
        lines += [said, *([note] if note else [])]
    return lines


def _where(cause: Cause) -> str | None:
    if not cause.file:
        return None
    return f"{_near(cause.file)}:{cause.line}" if cause.line else _near(cause.file)


def _near(file: str) -> str:
    """A path of the project as someone types it there."""
    path = Path(file)
    if path.is_absolute() and path.is_relative_to(Path.cwd()):
        return str(path.relative_to(Path.cwd()))
    return file


def _cause(run_id: str, asset: str | None) -> Cause | None:
    """Why the run failed, as its journal says. None when it has none."""
    from phlo.runs.tree import build_run_tree

    root = journal.journal_root()
    if root is None:
        return None
    # A run cut off by its container cannot say so itself; the services can.
    events = services.run_events(root, run_id, finished=True)
    return build_run_tree(run_id, events).cause(asset) if events else None
