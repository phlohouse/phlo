"""Say why an asset or a run is in the state it is in.

The answer keeps recorded facts and guesses apart. ``Cause`` is the error the
run recorded. ``Probably`` is a ranked guess, drawn from what differs from
earlier good runs, and is always labelled as one. Nothing is stated that the
run journal does not hold.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from phlo.runs import journal, services
from phlo.runs.causes import unreachable_host
from phlo.runs.diff import RunDiff, compare, earlier_good_runs, ranked
from phlo.runs.interrupted import note_interrupted
from phlo.runs.journal import short_run_id
from phlo.runs.tree import Cause, Node, RunTree, build_run_tree

MAX_GUESSES = 3
# What an error says when something the run talks to was not there to answer.
_LOST_CONNECTION = re.compile(
    r"connect|refused|unreachable|unavailable|time[d ]*out|broken pipe|reset by peer"
    r"|name resolution|name or service not known|no route to host"
    r"|bad gateway|service not|\b50[234]\b|remote end closed|end of file",
    re.IGNORECASE,
)


@dataclass
class Answer:
    """Why a subject (an asset or a run) is as it is."""

    subject: str
    status: str
    run_id: str
    headline: str
    cause: list[str] = field(default_factory=list)
    probably: list[str] = field(default_factory=list)
    not_cause: list[str] = field(default_factory=list)
    effect: list[str] = field(default_factory=list)
    next_steps: list[tuple[str, str]] = field(default_factory=list)
    note: str = ""
    since: str = ""
    # When it last worked, if the journal still has that run.
    last_good_at: str = ""
    diff: RunDiff | None = None

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return {
            "subject": self.subject,
            "status": self.status,
            "run_id": self.run_id,
            "headline": self.headline,
            "failing_since": self.since or None,
            "last_good_at": self.last_good_at or None,
            "note": self.note or None,
            "cause": self.cause,
            "probably": self.probably,
            "not": self.not_cause,
            "effect": self.effect,
            "next": [{"run": command, "for": purpose} for command, purpose in self.next_steps],
            "diff": self.diff.to_dict() if self.diff else None,
        }


def find_subject(root: Path, reference: str) -> tuple[journal.RunSummary, str | None] | None:
    """The run a reference means, and the asset when the reference names one.

    An asset name means its most recent run. Anything else is read as a run:
    an id, the start of one, ``last`` or ``last-failed``.
    """
    for summary in journal.list_runs(root):
        if reference in summary.assets:
            return summary, reference
    summary = journal.resolve_run(root, reference)
    return (summary, None) if summary is not None else None


def _failing_since(root: Path, tree: RunTree, asset: str | None) -> tuple[str, int]:
    """When the current streak of failed runs began, and how many runs it holds."""
    since, count = tree.started_at, 1
    for summary in journal.list_runs(root):
        if summary.run_id == tree.run_id or summary.started_at >= tree.started_at:
            continue
        if asset is not None and asset not in summary.assets:
            continue
        if summary.status != "failed":
            break
        since, count = summary.started_at, count + 1
    return since, count


def _local(moment: str) -> str:
    try:
        parsed = datetime.fromisoformat(moment)
    except ValueError:
        return moment or "an unknown time"
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M")


def _clock(moment: str) -> str:
    try:
        parsed = datetime.fromisoformat(moment)
    except ValueError:
        return moment
    return parsed.astimezone().strftime("%H:%M:%S")


def _commits(node: Node, found: list[Node]) -> list[Node]:
    for child in node.children:
        if child.kind == "commit" and not child.failed:
            found.append(child)
        _commits(child, found)
    return found


def _cause_lines(cause: Cause) -> list[str]:
    lines = cause.words()
    where = []
    if cause.file:
        location = f"{cause.file}:{cause.line}" if cause.line else cause.file
        where.append(f"at {location}" + (f" in {cause.function}" if cause.function else ""))
    if cause.stage:
        where.append(f"during {cause.stage}")
    if where:
        lines.append(", ".join(where))
    if cause.attempts > 1:
        if cause.error_type in {"OutOfMemory", "ContainerStopped"}:
            lines.append(f"{cause.attempts} times in this run")
        elif cause.same_error_attempts == cause.attempts:
            lines.append(f"the same error on all {cause.attempts} attempts")
        else:
            lines.append(
                f"{cause.same_error_attempts} of {cause.attempts} attempts ended in this error"
            )
    if cause.last_work:
        lines.append(f"last heard from the run: {cause.last_work}")
    return lines


def _names_service(text: str, service: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(service)}(?![\w-])", text, re.IGNORECASE) is not None


def _may_explain(tree: RunTree, cause: Cause | None, service: str) -> bool:
    """Whether losing ``service`` could give this error.

    An error that names a service is about that one. One about a lost
    connection that names nothing may be about any. Anything else, such as data
    that broke a contract, is not about a service at all.
    """
    if cause is None:
        return True
    text = f"{cause.error_type or ''} {cause.message}"
    if _names_service(text, service):
        return True
    down = {event.service for event in tree.services.went_down}
    known = down.union(tree.services.services)
    if any(_names_service(text, other) for other in known) or unreachable_host(text):
        return False
    return _LOST_CONNECTION.search(text) is not None


def _service_guesses(
    tree: RunTree, good: list[RunTree], cause: Cause | None
) -> tuple[list[str], list[str]]:
    """Services whose loss may explain the failure, and those that do not.

    The service that is the recorded cause is left out of both.
    """
    lost = tree.lost_to
    before = {(e.service, e.action) for e in good[0].services.went_down} if good else set()
    guesses, ruled_out = [], []
    for event in tree.services.went_down:
        if lost is not None and event.service == lost.service:
            continue
        if (event.service, event.action) in before:
            ruled_out.append(f"{event.service} {services.describe(event)} in the last good run too")
            continue
        if not _may_explain(tree, cause, event.service):
            ruled_out.append(
                f"{event.service} {services.describe(event)} meanwhile, but the error is not "
                "about it"
            )
            continue
        where = tree.at_work(event.at)
        when = "since" if event.action == "not_running" else "at"
        guesses.append(
            f"{event.service} {services.describe(event)} {when} {_clock(event.at)}"
            + (f", during {where}" if where else "")
        )
    return guesses, ruled_out


def _clip(message: str) -> str:
    """The start of a log line, which can hold a whole report."""
    first = message.strip().splitlines()[0]
    return first if len(first) <= 160 and first == message.strip() else f"{first[:160].rstrip()}…"


def _guesses(diff: RunDiff | None, cause: Cause, about_services: list[str]) -> list[str]:
    if diff is None:
        return about_services
    measured = [c for c in ranked(diff.changed) if c.measure not in {"outcome", "attempts"}]
    guesses = [
        *about_services,
        *(
            [f"the code is {diff.code[1]}, and the last good run was on {diff.code[0]}"]
            if diff.code
            else []
        ),
        *(f"{c.title}: {c.measure} {c.now}, {c.was}" for c in measured[:MAX_GUESSES]),
    ]
    guesses.extend(
        f'warned for the first time: "{_clip(message)}"'
        for message in diff.new_warnings[:MAX_GUESSES]
    )
    if not guesses:
        guesses.append(
            "nothing this run measured differs from the last good run, which points outside "
            "the run: the source, a service, or the code"
        )
    if cause.attempts > 1 and cause.same_error_attempts == cause.attempts:
        guesses.append("not a passing fault: retrying did not help")
    return guesses


def _effect(tree: RunTree, good: list[RunTree], asset: str | None) -> list[str]:
    lines: list[str] = []
    for step in tree.steps:
        if asset is not None and step.key != asset:
            continue
        written = _commits(step.last.node, [])
        if written:
            lines.extend(f"committed before the failure: {node.summary}" for node in written)
            continue
        if not step.failed:
            continue
        lines.append(f"{step.key}: no table commit was recorded in this run")
        for run in good:
            before = [
                node
                for earlier in run.steps
                if earlier.key == step.key
                for node in _commits(earlier.last.node, [])
            ]
            if before:
                table = before[-1].attributes.get("table") or "its table"
                lines.append(f"{table} was last committed by run {short_run_id(run.run_id)}")
                break
    return lines


def explain(root: Path, summary: journal.RunSummary, asset: str | None) -> Answer:
    """Build the answer for one run, about one asset when one was named."""
    tree = build_run_tree(summary.run_id, services.run_events(root, summary.run_id))
    note_interrupted([tree])
    whole = tree
    cut_off = False
    # An asset without a result may still be at work, or have been stopped.
    pending = tree.status in {"running", "cancelled", "interrupted"}
    if asset is not None:
        # Other assets in the same run have their own answer. A run cut off
        # by its container has no step for the asset, only the asset's name.
        cut_off = tree.lost_to is not None and asset in tree.assets and not tree.steps
        tree = tree if cut_off else tree.only({asset})
    subject = asset or f"run {short_run_id(tree.run_id)}"
    short = short_run_id(tree.run_id)
    if asset is not None and not tree.steps and not cut_off and not pending:
        return Answer(
            subject=subject,
            status="not_run",
            run_id=tree.run_id,
            headline=f"{subject} did not run in its most recent run ({short}).",
            next_steps=[(f"phlo why {short}", "why that run ended as it did")],
        )
    if tree.status != "failed":
        state = {
            "running": "is running",
            "cancelled": "was cancelled",
            "interrupted": "was interrupted",
        }.get(tree.status, "succeeded")
        again = [(whole.carry_on, "carry on, keeping finished steps")] if whole.carry_on else []
        return Answer(
            subject=subject,
            status=tree.status,
            run_id=tree.run_id,
            headline=f"{subject} {state} in its most recent run ({short}).",
            next_steps=[*again, (f"phlo logs --run {short}", "the full run")],
        )
    good = earlier_good_runs(root, tree)
    diff = compare(tree, good) if good else None
    cause = tree.cause(asset)
    since, runs = _failing_since(root, tree, asset)
    attempts = cause.attempts if cause else 1
    answer = Answer(
        subject=subject,
        status="failed",
        run_id=tree.run_id,
        headline=(
            f"{subject} has failed since {_local(since)} ({attempts} attempt"
            f"{'s' if attempts != 1 else ''} in the last run, {runs} run"
            f"{'s' if runs != 1 else ''})."
        ),
        since=since,
        diff=diff,
    )
    if diff is None:
        answer.note = "No earlier successful run is on record, so there is nothing to compare with."
    else:
        answer.note = "Cause is the error the run recorded. Probably is a guess from what changed."
    about_services, ruled_out = _service_guesses(tree, good, cause)
    if cause is not None:
        answer.cause = _cause_lines(cause)
        answer.probably = _guesses(diff, cause, about_services)
        if tree.lost_to is not None and not any(step.failed for step in tree.steps):
            answer.note = (
                "Cause is what the container runtime recorded: the run itself was cut off "
                "before it could report an error."
            )
    if diff is not None and diff.same:
        answer.not_cause = [f"as in the last good run: {', '.join(diff.same)}"]
    answer.not_cause.extend(ruled_out)
    answer.last_good_at = good[0].ended_at if good else ""
    answer.effect = _effect(tree, good, asset)
    answer.next_steps = [(f"phlo logs --run {short}", "the full run")]
    # That compares the whole run, which may have no earlier good run where this asset has one.
    if good if tree is whole else earlier_good_runs(root, whole):
        answer.next_steps.append((f"phlo logs --run {short} --diff", "against the last good run"))
    # What failed, not what merely ran first.
    again = next((step for step in tree.steps if step.failed), None) or next(iter(tree.steps), None)
    target = asset or (",".join(again.assets) if again else None)
    if target:
        key = tree.partitions.get(target) or (tree.partition if "," in target else None)
        partition = f" --partition {key}" if key else ""
        command = "phlo try run" if tree.private else "phlo run"
        answer.next_steps.append((f"{command} {target}{partition}", "try again"))
    return answer
