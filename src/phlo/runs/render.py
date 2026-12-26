"""Print a run tree for a terminal."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from phlo.orchestrators.selection import runs_in_container
from phlo.runs.diff import Change, RunDiff, ranked, template
from phlo.runs.journal import RunSummary, short_run_id
from phlo.runs.now import Running, Unusual, View
from phlo.runs.services import DOWN_ACTIONS, ServiceLine, describe
from phlo.runs.tree import Attempt, Node, RunTree, Step, step_cause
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
        if node.attributes.get("kept"):
            # Debug detail kept because the step failed: shown when asked for.
            return verbose or min_level <= 10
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
    if node.kind == "check" and node.summary:
        # Its summary ends in the verdict.
        parts[-1] = style(node.summary, fg="red") if node.failed else node.summary
    elif node.kind in {"stage", "step", "commit", "query"} or node.failed:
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
    told: bool,
) -> None:
    """Add a step's lines; ``told`` says the run's cause at the end is this step's error."""
    total = len(step.attempts)
    chosen = attempt if attempt is not None else step.last.number
    if total == 1:
        only = step.last.node
        failed = style("failed", fg="red", bold=True)
        head = [style(step.key, bold=True), failed if step.failed else _outcome(only, style)]
        head.append(style(duration(only.duration_ms), dim=True))
        lines.append("  ".join(p for p in head if p))
        _children(only, "", lines, style, verbose=verbose, min_level=min_level)
        _step_error(step, lines, style, told=told)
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
    _step_error(step, lines, style, told=told)


def render_step(step: Step) -> list[str]:
    """One step's last attempt as plain lines, with its error when it failed."""
    lines: list[str] = []
    _step(step, lines, plain, attempt=None, verbose=False, min_level=20, told=False)
    return lines


def _step_error(step: Step, lines: list[str], style: Style, *, told: bool) -> None:
    """Say why a step failed, unless the end of the listing does."""
    if told or not step.failed:
        return
    cause = step_cause(step)
    kind = f"{cause.error_type}: " if cause.error_type else ""
    first = cause.message.splitlines()[0] if cause.message else ""
    lines.append(style(f"   error {kind}{first}", fg="red"))


def render_cause(tree: RunTree, style: Style = plain) -> list[str]:
    """The lines saying why the run failed and what to look at next."""
    cause = tree.cause()
    if cause is None:
        return []
    kind = f"{cause.error_type}: " if cause.error_type else ""
    message = "\n       ".join(cause.message.splitlines())
    lines = [f"{style('Cause', fg='red', bold=True)}  {kind}{message}"]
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
        if cause.error_type in {"OutOfMemory", "ContainerStopped"}:
            lines.append(f"       {cause.attempts} times in this run")
        elif cause.same_error_attempts == cause.attempts:
            lines.append(f"       the same error on all {cause.attempts} attempts")
        else:
            lines.append(
                f"       {cause.same_error_attempts} of {cause.attempts} attempts "
                "failed with this error"
            )
    if cause.not_run:
        lines.append(f"       did not run: {', '.join(cause.not_run)}")
    if cause.last_work:
        lines.append(f"       last heard from the run: {cause.last_work}")
    return lines


_CONTEXT_SHOWN = 5


def _repeats(lines: list[ServiceLine]) -> list[tuple[ServiceLine, int]]:
    """Lines that say the same thing, as one line and a count."""
    grouped: dict[tuple[str | None, str], tuple[ServiceLine, int]] = {}
    for line in lines:
        key = (line.level, template(line.text))
        first, count = grouped.get(key, (line, 0))
        grouped[key] = (first, count + 1)
    return list(grouped.values())


def _service_events(tree: RunTree, style: Style, verbose: bool) -> dict[str, list[str]]:
    """Per service, what its container did: going down first, then anything else."""
    report = tree.services
    entries: dict[str, list[str]] = {}
    for event in report.went_down:
        same = [
            other
            for other in report.events
            if other.service == event.service and other.action == event.action
        ]
        text = style(describe(event), fg="red")
        if event.action == "not_running":
            text += f"  since {clock(event.at)}"
        elif len(same) > 1:
            text += f"  {len(same)} times, {clock(same[0].at)} to {clock(same[-1].at)}"
        else:
            where = tree.at_work(event.at)
            text += f"  {style(clock(event.at), dim=True)}" + (f"  during {where}" if where else "")
            if event.action != "out_of_memory" and not report.came_back(event):
                text += "  and did not come back"
        if event.ran_the_run:
            text += "  (this run was running in it)"
        entries.setdefault(event.service, []).append(text)
    for event in report.events:
        if event.action in DOWN_ACTIONS or (event.action == "started" and not verbose):
            continue
        text = f"{style(describe(event), fg='yellow')}  {style(clock(event.at), dim=True)}"
        entries.setdefault(event.service, []).append(text)
    return entries


def _service_output(written: list[ServiceLine], style: Style, verbose: bool) -> list[str]:
    """A service's last words before it went down, then its warnings and errors."""
    entries = []
    context = [line for line in written if line.context]
    if context:
        entries.append(style("its last lines before that:", dim=True))
        shown = context if verbose else context[-_CONTEXT_SHOWN:]
        entries.extend(style(f"  {line.text}", dim=True) for line in shown)
    for line, count in _repeats([line for line in written if not line.context]):
        colour = "red" if line.level == "error" else "yellow"
        times = f"  x{count}" if count > 1 else ""
        entries.append(style(f"{line.level:<5} {line.text}", fg=colour) + times)
    return entries


def service_lines(tree: RunTree, *, style: Style = plain, verbose: bool = False) -> list[str]:
    """What the project's services did while the run was going."""
    report = tree.services
    if not report.swept:
        if not tree.failed or not runs_in_container():
            return []
        return [style("services  what they did during this run is not known", dim=True)]
    by_service = _service_events(tree, style, verbose)
    for service in report.services:
        written = [line for line in report.lines if line.service == service]
        said = _service_output(written, style, verbose)
        if said:
            by_service.setdefault(service, []).extend(said)
    quiet = [service for service in report.services if service not in by_service]
    if not by_service:
        if report.recorded:
            return [style(f"services  nothing to report from {len(quiet)} services", dim=True)]
        if not tree.failed:
            return []
        text = "services  nothing found, but they were not being watched for the whole run"
        return [style(text, dim=True)]
    lines = [style("services during this run", bold=True)]
    names = list(by_service)
    for index, service in enumerate(names):
        last = index == len(names) - 1 and not quiet
        entries = by_service[service]
        lines.append(f"{'└─ ' if last else '├─ '}{style(service, bold=True)}  {entries[0]}")
        lines.extend(f"{'   ' if last else '│  '}{entry}" for entry in entries[1:])
    if quiet:
        lines.append("└─ " + style(f"{len(quiet)} others had nothing to report", dim=True))
    return lines


def _kept(node: Node) -> int:
    own = 1 if node.kind == "log" and node.attributes.get("kept") else 0
    return own + sum(_kept(child) for child in node.children)


def kept_detail(tree: RunTree) -> int:
    """How many lines of debug detail the run kept because a step failed."""
    in_steps = sum(_kept(attempt.node) for step in tree.steps for attempt in step.attempts)
    return in_steps + sum(_kept(node) for node in tree.loose)


def _no_steps(tree: RunTree) -> str:
    """What to say about a run that recorded no finished step."""
    if tree.status == "running":
        return "No step has finished yet."
    # The deepest piece of work each step had under way when the run ended.
    where: dict[str, str] = {}
    for note in tree.open_work():
        if note.step and (note.name != note.step or note.step not in where):
            where[note.step] = note.step if note.name == note.step else f"{note.step} > {note.name}"
    if where:
        return f"No step finished; it ended during {', '.join(sorted(where.values()))}."
    return "No steps were recorded for this run."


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
    short = short_run_id(tree.run_id)
    status = {
        "failed": style("failed", fg="red", bold=True),
        "ok": style("ok", fg="green", bold=True),
        "running": style("running", fg="cyan", bold=True),
        "cancelled": style("cancelled", fg="yellow", bold=True),
        "interrupted": style("interrupted", fg="yellow", bold=True),
    }[tree.status]
    head = [f"run {short}", status]
    took = duration(tree.duration_ms)
    if took:
        head.append(("in " if tree.status == "ok" else "after ") + took)
    if tree.partition:
        head.append(f"partition {tree.partition}")
    if tree.private:
        head.append("on a private copy")
    started = clock(tree.started_at)
    if started:
        head.append(f"started {started}")
    if tree.version:
        head.append(f"on {tree.version.label}")
    lines = ["  ".join(head), ""]
    cause = tree.cause()
    for step in tree.steps:
        _step(
            step,
            lines,
            style,
            attempt=attempt,
            verbose=verbose,
            min_level=min_level,
            told=cause is not None and cause.step == step.key,
        )
        lines.append("")
    loose = [n for n in tree.loose if _visible(n, verbose=verbose, min_level=min_level)]
    if loose:
        lines.append(style("outside any step", bold=True))
        for index, node in enumerate(loose):
            lines.append(f"{'└─ ' if index == len(loose) - 1 else '├─ '}{_line(node, style)}")
        lines.append("")
    about_services = service_lines(tree, style=style, verbose=verbose)
    if about_services:
        lines.extend(about_services)
        lines.append("")
    about_cause = render_cause(tree, style)
    if about_cause:
        lines.extend(about_cause)
        lines.append("")
    kept = kept_detail(tree)
    if kept and not verbose and min_level > 10:
        lines.append(
            style(
                f"{kept:,} line{' of debug detail was' if kept == 1 else 's of debug detail were'}"
                " kept because the run failed:"
                f" phlo logs --run {short} --verbose",
                dim=True,
            )
        )
    if not tree.steps and not loose and not about_cause:
        lines.append(_no_steps(tree))
    if tree.status == "interrupted":
        lines.append(f"Its process is gone. Carry on with it: {tree.carry_on}")
    while lines and not lines[-1]:
        lines.pop()
    return lines


def render_runs(runs: list[RunSummary], *, style: Style = plain) -> list[str]:
    """Recent runs, one per line, newest first."""
    lines = []
    width = max([9, *(len(run.status) for run in runs)])
    colours = {"failed": "red", "ok": "green", "running": "cyan"}
    for run in runs:
        status = style(f"{run.status:<{width}}", fg=colours.get(run.status, "yellow"))
        when = _started(run.started_at)
        assets = ", ".join(run.assets[:3]) + (" ..." if len(run.assets) > 3 else "")
        partition = f"  partition {run.partition}" if run.partition else ""
        private = "  (on a private copy)" if run.private else ""
        version = f"  on {run.version.label}" if run.version else ""
        lines.append(
            f"{short_run_id(run.run_id)}  {status}  {when:<19}  {assets or '-'}{partition}{private}"
            f"{version}"
        )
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
        lines.append(f"  {head} " + f"\n{' ' * 12}".join(entry.splitlines()))
    return lines


def describe_change(change: Change) -> str:
    """One changed number or outcome, as a phrase."""
    if change.measure == "outcome":
        return f"{change.title}: {change.now}, {change.was}"
    return f"{change.title}: {change.measure} {change.now}, {change.was}"


def render_diff(diff: RunDiff, *, style: Style = plain) -> list[str]:
    """What differs between a run and the last good run of the same steps."""
    took = duration(diff.baseline_duration_ms)
    head = f"run {short_run_id(diff.run_id)} against run {short_run_id(diff.baseline_id)}"
    head += f"  started {_when(diff.baseline_started_at)}"
    if took:
        head += f"  succeeded in {took}"
    lines = [head]
    if diff.history > 1:
        lines.append(f"numbers are judged against the last {diff.history} good runs")
    if diff.code:
        lines.append(f"the code is another version: {diff.code[0]} then, {diff.code[1]} now")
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
    colour = {"failed": "red", "ok": "green", "cancelled": "yellow", "interrupted": "yellow"}.get(
        answer.status, "cyan"
    )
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


# -- now and unusual -------------------------------------------------------------

_KIND_COLOURS = {
    "failed": "red",
    "down": "red",
    "silent": "red",
    "interrupted": "yellow",
    "new": "magenta",
    "changed": "yellow",
    "stopped": "yellow",
    "restarted": "yellow",
    "unhealthy": "yellow",
}


def window_name(seconds: float) -> str:
    """A window as people say it: last hour, last 10 minutes, last 2 days."""
    for size, one, many in (
        (86400, "day", "days"),
        (3600, "hour", "hours"),
        (60, "minute", "minutes"),
    ):
        if seconds >= size and seconds % size == 0:
            count = int(seconds // size)
            return f"last {one}" if count == 1 else f"last {count} {many}"
    return f"last {int(seconds)} seconds"


def running_line(run: Running, style: Style = plain) -> str:
    """One run that is under way."""
    parts = [style(run.what, bold=True)]
    if run.partition:
        parts.append(f"partition {run.partition}")
    parts.append(run.doing)
    took = f"{duration(run.elapsed_ms)} so far" + (f" ({run.usual})" if run.usual else "")
    parts.append(style(took, fg="yellow") if run.slow else took)
    return f"  {style('▶', fg='cyan')} {' · '.join(parts)}  {style('run ' + short_run_id(run.run_id), dim=True)}"


def unusual_lines(items: list[Unusual], style: Style = plain) -> list[str]:
    """Unusual things, one per line, in aligned columns."""
    width = min(max((len(item.subject) for item in items), default=0), 28)
    kinds = max([9, *(len(item.kind) for item in items)])
    lines = []
    for item in items:
        kind = style(f"{item.kind:<{kinds}}", fg=_KIND_COLOURS.get(item.kind))
        hint = f"  {style(item.hint, dim=True)}" if item.hint else ""
        when = clock(item.at) or "        "
        lines.append(
            f"  {style(when, dim=True)}  {kind}  {item.subject:<{width}}  {item.text}{hint}"
        )
    return lines


def render_view(view: View, *, style: Style = plain) -> list[str]:
    """What ``phlo logs`` shows by default: now, unusual, quiet."""
    lines = [style("NOW", bold=True)]
    lines.extend(running_line(run, style) for run in view.now)
    if not view.now:
        lines.append("  nothing is running")
    lines.extend(["", style(f"UNUSUAL · {window_name(view.window_seconds)}", bold=True)])
    lines.extend(unusual_lines(view.unusual, style))
    if not view.unusual:
        lines.append("  nothing")
    footer = []
    if view.quiet:
        footer.append(
            f"{style('QUIET', bold=True)}  {' · '.join(view.quiet)}:"
            f" nothing unusual in {view.quiet_lines:,} lines"
        )
    if view.learning:
        footer.append(
            f"{style('LEARNING', bold=True)}  {' · '.join(view.learning)}:"
            " watched for under an hour, so nothing they write is called new yet"
        )
    if view.note:
        footer.append(style(view.note, dim=True))
    if footer:
        lines.extend(["", *footer])
    return lines
