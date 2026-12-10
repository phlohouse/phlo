"""Print a run tree for a terminal."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from phlo.runs.diff import Change, RunDiff, ranked
from phlo.runs.journal import RunSummary
from phlo.runs.tree import Attempt, Node, RunTree, Step
from phlo.runs.why import Answer

Style = Callable[..., str]
_LOG_LEVELS = {"debug": 10, "info": 20, "warn": 30, "warning": 30, "error": 40, "critical": 50}


def plain(text: str, **_: object) -> str:
    """Style function that adds nothing (no colour)."""
    return text


def duration(ms: float | None) -> str:
    """A duration people read at a glance: 240ms, 1.5s, 1m 49s."""
    if ms is None:
        return ""
    if ms < 1000:
        return f"{ms:.0f}ms"
    seconds = ms / 1000.0
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(int(round(seconds)), 60)
    if minutes < 60:
        return f"{minutes}m {rest:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def clock(moment: str) -> str:
    """Local wall-clock time of an event."""
    try:
        parsed = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return parsed.astimezone().strftime("%H:%M:%S")


def _started(moment: str) -> str:
    """Local date and time a run started, or a dash when it is not known."""
    try:
        parsed = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    except ValueError:
        return "-"
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _outcome(node: Node, style: Style) -> str:
    if node.failed:
        return style("failed", fg="red", bold=True)
    if node.outcome in {"partial", "cancelled"}:
        return style(node.outcome, fg="yellow")
    return style("ok", fg="green")


def _visible(node: Node, *, verbose: bool, min_level: int) -> bool:
    if node.detail and not verbose:
        return False
    if node.attributes.get("standing") and not verbose:
        # Notices about how the project is set up repeat in every run.
        return False
    if node.kind == "log":
        level = _LOG_LEVELS.get(node.label, 20)
        if node.attributes.get("origin") == "user":
            return level >= min_level
        # phlo's and libraries' own lines: warnings and worse only, unless
        # more was asked for.
        return level >= (10 if verbose else max(min_level, 30))
    return True


def _line(node: Node, style: Style) -> str:
    if node.kind == "log":
        colour = {"error": "red", "critical": "red", "warn": "yellow", "warning": "yellow"}.get(
            node.label
        )
        tag = "warn" if node.label == "warning" else node.label
        if node.attributes.get("stream"):
            tag = "print"
        text = f"{tag:<5} {node.summary}"
        return style(text, fg=colour) if colour else style(text, dim=tag in {"debug"})
    parts = [style(node.label, bold=node.kind == "stage")]
    if node.summary:
        parts.append(node.summary)
    if node.kind in {"stage", "step", "commit", "query"} or node.failed:
        parts.append(_outcome(node, style))
    took = duration(node.duration_ms)
    if took and node.kind != "check":
        parts.append(style(took, dim=True))
    return "  ".join(parts)


def _children(
    node: Node, prefix: str, lines: list[str], style: Style, *, verbose: bool, min_level: int
) -> None:
    shown = [c for c in node.children if _visible(c, verbose=verbose, min_level=min_level)]
    error = node.error if node.kind == "stage" and node.failed else None
    for index, child in enumerate(shown):
        last = index == len(shown) - 1 and error is None
        lines.append(f"{prefix}{'└─ ' if last else '├─ '}{_line(child, style)}")
        _children(
            child,
            prefix + ("   " if last else "│  "),
            lines,
            style,
            verbose=verbose,
            min_level=min_level,
        )
    if error is not None:
        kind = error.get("exception_type") or node.attributes.get("error_type") or "error"
        lines.append(f"{prefix}└─ " + style(f"error {kind}: {error.get('message')}", fg="red"))


def _attempt_line(attempt: Attempt, style: Style, *, total: int) -> str:
    node = attempt.node
    head = f"attempt {attempt.number} of {total}"
    parts = [head, _outcome(node, style), style(duration(node.duration_ms), dim=True)]
    started = clock(node.at)
    if started:
        parts.append(style(started, dim=True))
    return "  ".join(p for p in parts if p)


def _step(
    step: Step,
    lines: list[str],
    style: Style,
    *,
    attempt: int | None,
    verbose: bool,
    min_level: int,
) -> None:
    total = len(step.attempts)
    chosen = attempt if attempt is not None else step.last.number
    if total == 1:
        only = step.last.node
        head = [style(step.key, bold=True), _outcome(only, style)]
        head.append(style(duration(only.duration_ms), dim=True))
        lines.append("  ".join(p for p in head if p))
        _children(only, "", lines, style, verbose=verbose, min_level=min_level)
        return
    lines.append(style(step.key, bold=True))
    for index, item in enumerate(step.attempts):
        last = index == total - 1
        lines.append(f"{'└─ ' if last else '├─ '}{_attempt_line(item, style, total=total)}")
        if item.number == chosen:
            _children(
                item.node,
                "   " if last else "│  ",
                lines,
                style,
                verbose=verbose,
                min_level=min_level,
            )


def render_cause(tree: RunTree, style: Style = plain) -> list[str]:
    """The lines saying why the run failed and what to look at next."""
    cause = tree.cause()
    if cause is None:
        return []
    kind = f"{cause.error_type}: " if cause.error_type else ""
    lines = [f"{style('Cause', fg='red', bold=True)}  {kind}{cause.message}"]
    where = []
    if cause.file:
        location = f"{cause.file}:{cause.line}" if cause.line else cause.file
        where.append(f"raised at {location}")
        if cause.function:
            where.append(f"in {cause.function}")
    if cause.stage:
        where.append(f"during {cause.stage}")
    if where:
        lines.append(f"       {' '.join(where)}")
    if cause.attempts > 1:
        if cause.same_error_attempts == cause.attempts:
            lines.append(f"       the same error on all {cause.attempts} attempts")
        else:
            lines.append(
                f"       {cause.same_error_attempts} of {cause.attempts} attempts "
                "failed with this error"
            )
    if cause.not_run:
        lines.append(f"       did not run: {', '.join(cause.not_run)}")
    return lines


def render_tree(
    tree: RunTree,
    *,
    style: Style = plain,
    attempt: int | None = None,
    verbose: bool = False,
    level: str = "info",
) -> list[str]:
    """The whole run as lines of text."""
    min_level = _LOG_LEVELS.get(level.lower(), 20)
    short = tree.run_id[:8]
    status = {
        "failed": style("failed", fg="red", bold=True),
        "ok": style("ok", fg="green", bold=True),
        "running": style("running", fg="cyan", bold=True),
    }[tree.status]
    head = [f"run {short}", status]
    took = duration(tree.duration_ms)
    if took:
        head.append(("after " if tree.failed else "in ") + took)
    if tree.partition:
        head.append(f"partition {tree.partition}")
    started = clock(tree.started_at)
    if started:
        head.append(f"started {started}")
    lines = ["  ".join(head), ""]
    for step in tree.steps:
        _step(step, lines, style, attempt=attempt, verbose=verbose, min_level=min_level)
        lines.append("")
    loose = [n for n in tree.loose if _visible(n, verbose=verbose, min_level=min_level)]
    if loose:
        lines.append(style("outside any step", bold=True))
        for index, node in enumerate(loose):
            lines.append(f"{'└─ ' if index == len(loose) - 1 else '├─ '}{_line(node, style)}")
        lines.append("")
    cause = render_cause(tree, style)
    if cause:
        lines.extend(cause)
        lines.append("")
    if not tree.steps and not loose:
        lines.append("No steps were recorded for this run.")
    while lines and not lines[-1]:
        lines.pop()
    return lines


def render_runs(runs: list[RunSummary], *, style: Style = plain) -> list[str]:
    """Recent runs, one per line, newest first."""
    lines = []
    for run in runs:
        status = {
            "failed": style(f"{'failed':<7}", fg="red"),
            "ok": style(f"{'ok':<7}", fg="green"),
            "running": style(f"{'running':<7}", fg="cyan"),
        }[run.status]
        when = _started(run.started_at)
        assets = ", ".join(run.assets[:3]) + (" ..." if len(run.assets) > 3 else "")
        partition = f"  partition {run.partition}" if run.partition else ""
        lines.append(f"{run.run_id[:8]}  {status}  {when:<19}  {assets or '-'}{partition}")
    return lines


def live_line(node: Node, *, depth: int, style: Style = plain) -> str:
    """One finished piece of work, for the live view of a running command."""
    return f"{'  ' * depth}{clock(node.at)}  {_line(node, style)}"


def _when(moment: str) -> str:
    return _started(moment) if moment else "-"


def _section(name: str, entries: list[str], style: Style, **colour: object) -> list[str]:
    lines = []
    for index, entry in enumerate(entries):
        head = style(f"{name:<9}", **colour) if index == 0 else " " * 9
        lines.append(f"  {head} {entry}")
    return lines


def describe_change(change: Change) -> str:
    """One changed number or outcome, as a phrase."""
    if change.measure == "outcome":
        return f"{change.title}: {change.now}, {change.was}"
    return f"{change.title}: {change.measure} {change.now}, {change.was}"


def render_diff(diff: RunDiff, *, style: Style = plain) -> list[str]:
    """What differs between a run and the last good run of the same steps."""
    took = duration(diff.baseline_duration_ms)
    head = f"run {diff.run_id[:8]} against run {diff.baseline_id[:8]}"
    head += f"  started {_when(diff.baseline_started_at)}"
    if took:
        head += f"  succeeded in {took}"
    lines = [head]
    if diff.history > 1:
        lines.append(f"numbers are judged against the last {diff.history} good runs")
    lines.append("")
    if diff.same:
        lines.extend(_section("same", [" · ".join(diff.same)], style, fg="green"))
    changed = [describe_change(c) for c in ranked(diff.changed)]
    lines.extend(_section("changed", changed, style, fg="yellow"))
    said = [f'"{message}"' for message in diff.new_messages]
    lines.extend(_section("new", [*diff.new, *said], style, fg="red"))
    lines.extend(_section("missing", diff.missing, style, fg="red"))
    if not (changed or diff.new or said or diff.missing):
        lines.append("  Nothing this run recorded differs from the last good run.")
    return lines


def render_answer(answer: Answer, *, style: Style = plain) -> list[str]:
    """The answer to ``phlo why``: facts and guesses, labelled apart."""
    colour = {"failed": "red", "ok": "green"}.get(answer.status, "cyan")
    lines = [style(answer.headline, fg=colour, bold=True)]
    if answer.status != "failed":
        lines.append("")
    else:
        lines.append("")
        lines.extend(_section("Cause", answer.cause, style, bold=True))
        lines.extend(_section("Probably", answer.probably, style, bold=True))
        lines.extend(_section("Not", answer.not_cause, style, bold=True))
        lines.extend(_section("Effect", answer.effect, style, bold=True))
        if answer.note:
            lines.extend(["", f"  {answer.note}"])
        lines.append("")
    width = max((len(command) for command, _ in answer.next_steps), default=0)
    steps = [f"{command:<{width}}  {purpose}" for command, purpose in answer.next_steps]
    lines.extend(_section("Next", steps, style, bold=True))
    return lines
