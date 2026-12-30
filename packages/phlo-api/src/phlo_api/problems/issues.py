"""Issues in the tracker where the team keeps its work, and what phlo writes in them."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from zoneinfo import ZoneInfo

from phlo.application.discovery import discover_capabilities
from phlo.capabilities import list_capabilities, resolve_capability
from phlo.capabilities.issue_trackers import (
    IssuePlace,
    IssueTracker,
    IssueTrackerError,
    MadeIssue,
)

from phlo_api.api.operation_controls import project_root
from phlo_api.errors import BadGatewayError, ConflictError, NotFoundError
from phlo_api.problems.store import Problem

_NAMED_TABLES = 10


def trackers() -> dict[str, IssueTracker]:
    """The installed issue trackers, by name."""
    if not list_capabilities("issue_tracker"):
        discover_capabilities()
    found = {}
    for name in list_capabilities("issue_tracker"):
        if resolution := resolve_capability("issue_tracker", name):
            found[name] = resolution.provider
    return dict(sorted(found.items()))


def _ready(name: str) -> IssueTracker:
    tracker = trackers().get(name)
    if tracker is None:
        raise NotFoundError("No installed package makes issues there.")
    if missing := tracker.setup(project_root()):
        raise ConflictError(missing.message)
    return tracker


def places(name: str) -> list[IssuePlace]:
    """Where issues can go in one tracker, the usual place first."""
    tracker = _ready(name)
    try:
        return tracker.places(project_root())
    except IssueTrackerError as exc:
        raise BadGatewayError(str(exc)) from exc


def create(name: str, place: str, title: str, text: str) -> MadeIssue:
    """Make an issue now. What the tracker says when it does not is for the person who asked."""
    tracker = _ready(name)
    try:
        return tracker.create(project_root(), place, title, text)
    except IssueTrackerError as exc:
        raise BadGatewayError(str(exc)) from exc


def draft(problem: Problem, domains: Sequence[str], zone: ZoneInfo) -> str:
    """What an issue about a problem says to somebody who may not have phlo open."""
    parts = [_what(problem, domains, zone)]
    if problem.kind != "check" and problem.says:
        parts.append(problem.says)
    if len(problem.asset_ids) > 1:
        named = [f"- `{one}`" for one in problem.asset_ids[:_NAMED_TABLES]]
        if more := len(problem.asset_ids) - len(named):
            named.append(f"- and {more} more")
        parts.append("\n".join(["Tables", *named]))
    return "\n\n".join(parts)


def holds(problem: Problem) -> str:
    """What the draft gives away, for whoever is about to make it."""
    if problem.kind == "load":
        return "It holds the error and the names of tables."
    if problem.kind == "report":
        return "It holds what was reported and the name of the table."
    return "It holds the name of the table, and no rows."


def _what(problem: Problem, domains: Sequence[str], zone: ZoneInfo) -> str:
    since = _moment(problem.began_at, zone)
    table = f"`{problem.asset_ids[0]}`" if problem.asset_ids else "a table"
    if problem.kind == "report":
        return f"Reported about the table {table} at {since}."
    if problem.kind == "late":
        text = f"The table {table} should have been updated by {since}."
        if updated := problem.facts.get("updated_at"):
            text += f" It was last updated at {_moment(datetime.fromisoformat(updated), zone)}."
        return text
    if problem.kind == "check":
        rows, of = problem.facts.get("failed_rows"), problem.facts.get("all_rows")
        fails = "fails" if rows is None else f"finds {_rows(rows)}{f' of {of:,}' if of else ''}"
        named = f"The check `{problem.facts.get('check')}` of the table {table}"
        about = f" It checks: {problem.says.rstrip('.')}." if problem.says else ""
        return f"{named} {fails}. It has failed since {since}.{about}"
    count = len(problem.asset_ids)
    if count == 1:
        return f"The table {table} could not be loaded since {since}."
    where = f" in {len(domains)} domains" if len(domains) > 1 else ""
    return f"{count} tables{where} could not be loaded since {since}."


def _rows(count: int) -> str:
    return "1 row" if count == 1 else f"{count:,} rows"


def _moment(at: datetime, zone: ZoneInfo) -> str:
    there = at.astimezone(zone)
    return f"{there:%H:%M} ({there.tzname()}) on {there.day} {there:%B %Y}"


def about_table(text: str, asset: str) -> str:
    """What somebody asks for, with the table that they were looking at."""
    return "\n\n".join(
        part for part in (text.strip(), f"About the table `{asset}` in phlo.") if part
    )
