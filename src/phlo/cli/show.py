"""What every command prints, in one look: how far it is, the result, facts and what to do next.

A command that takes a while runs under ``working``. A terminal then shows its steps while
they happen and takes them away once they worked; one that fails stays, with its reason.
Elsewhere (a log, a pipe, CI) each step is one line when it ends. What a command did ends
with ``done``, a list is a ``table``, and ``detail`` is for how it went about it, which only
``--verbose`` shows. A failure is raised (``phlo.cli.output.user_error``) and shown by
``failure``. No other function in ``phlo.cli`` chooses symbols, colours or columns.
"""

from __future__ import annotations

import contextlib
import functools
import os
import shutil
import sys
import textwrap
import threading
import time
from collections import deque
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import IO, Any, Literal

import click
from click.utils import strip_ansi

from phlo.cli.launcher_link import launchers_terminal
from phlo.config.process import CoreProcessSettings, process_override
from phlo.hostjobs import steps

Facts = Mapping[str, Any] | Sequence[tuple[str, Any]]
Next = Sequence[tuple[str, str]]

_PLAIN = {"✓": "ok", "✗": "x", "●": ">", "·": "-", "!": "!"}
_COLOURS = {"✓": "green", "✗": "red", "●": "blue", "!": "yellow"}
_LAST_LINES = 10
# Of an image that did not build, the step that failed comes before the file it is in.
_KEPT_LINES = 80
# What a step is called in the list. Observatory shows the whole name.
_SHORT = {
    "Install its package": "Packages",
    "Put it in the project": "Settings",
    "Take it out of the project": "Settings",
    "Take its package out": "Packages",
    "Put the project back as it was": "Putting the project back",
}
# An error is written as what follows "Error:". On a line of its own it is a sentence, unless
# it begins with a name (`dbt is not installed`, `orders failed`), which stays as it is.
_BEGINS_A_SENTENCE = frozenset(
    [
        "a",
        "an",
        "the",
        "this",
        "these",
        "that",
        "there",
        "could",
        "cannot",
        "no",
        "not",
        "say",
        "choose",
        "name",
        "confirm",
        "standard",
        "source",
        "target",
        "merge",
        "branch",
        "commit",
        "reference",
        "table",
        "file",
        "service",
        "services",
        "asset",
        "project",
        "pipeline",
        "port",
        "run",
        "query",
        "container",
        "invalid",
        "confirmation",
        "materialization",
        "dev",
        "sync",
        "notebooks",
        "file",
    ]
)


class _Last:
    """What was printed last, for the empty lines between the parts of an answer."""

    #: The stream that an empty line ended.
    gap: Any = None
    #: Whether the last thing was a table.
    table = False
    #: Whether a command at work printed anything since it began.
    wrote = False


def _say(text: str, *, err: bool = False) -> None:
    """Print lines. Two parts that both ask for an empty line between them get one."""
    if _on_screen():
        with paused():
            _say(text, err=err)
        return
    stream = sys.stderr if err else sys.stdout
    if text or _Last.gap is not stream:
        click.echo(text, err=err)
    _Last.gap = stream if not text or text.endswith("\n") else None
    _Last.table, _Last.wrote = False, True


def _on_screen() -> bool:
    """Whether the steps of the command at work are on the screen now, below what is printed."""
    live = _at_work[0]._live if _at_work else None
    return live is not None and live.is_started


def at_a_terminal() -> bool:
    """Whether a person's terminal shows this, also where another phlo command passes it on."""
    return sys.stdout.isatty() or bool(launchers_terminal())


def color_disabled() -> bool:
    """Whether this invocation runs without colour (``--no-color`` or ``NO_COLOR``)."""
    ctx = click.get_current_context(silent=True)
    return bool(os.environ.get("NO_COLOR")) or (ctx is not None and ctx.color is False)


def verbose() -> bool:
    """Whether this run says how it goes about it (``--verbose``)."""
    ctx = click.get_current_context(silent=True)
    return bool(ctx is not None and ctx.meta.get("phlo_verbose")) or (
        process_override(CoreProcessSettings, "phlo_verbose") == "1"
    )


def _json() -> bool:
    ctx = click.get_current_context(silent=True)
    return bool(ctx is not None and ctx.meta.get("phlo_json"))


def _has_a_document() -> bool:
    """Whether the command writes a JSON document itself, which holds the result already."""
    ctx = click.get_current_context(silent=True)
    return bool(ctx is not None and ctx.meta.get("phlo_json_native"))


def _can_write(text: str, stream: IO[str]) -> bool:
    try:
        text.encode(getattr(stream, "encoding", None) or "utf-8")
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def mark(symbol: str, *, err: bool = False) -> str:
    """A symbol in its colour, or a word for it where the output cannot hold it."""
    stream = sys.stderr if err else sys.stdout
    text = symbol if _can_write(symbol, stream) else _PLAIN.get(symbol, symbol)
    return click.style(text, fg=_COLOURS.get(symbol))


def styled(text: str, **look: Any) -> str:
    """Text in the look that a tree of a run gives it, which is drawn outside the commands."""
    return click.style(text, **look)


def dim(text: str) -> str:
    """Text that matters less than what is beside it."""
    return click.style(text, dim=True)


def bold(text: str) -> str:
    """Text to read first, such as a result or a command to type."""
    return click.style(text, bold=True)


def seconds(took: float) -> str:
    """How long something took, as short as it can be said."""
    if took < 10:
        return f"{took:.1f} s"
    if took < 60:
        return f"{took:.0f} s"
    return f"{int(took) // 60} min {int(took) % 60} s"


def minute(moment: datetime | str | float | None) -> str:
    """A moment as a person reads it, on this computer's clock: ``2026-12-31 14:05``."""
    if moment is None or moment == "":
        return "-"
    if isinstance(moment, str):
        try:
            moment = datetime.fromisoformat(moment)
        except ValueError:
            return moment
    elif isinstance(moment, (int, float)):
        moment = datetime.fromtimestamp(moment, UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return f"{moment.astimezone():%Y-%m-%d %H:%M}"


def count(number: int, noun: str, many: str | None = None) -> str:
    """``1 row``, ``2 rows``, ``1,200 rows``."""
    return f"{number:,} {noun if number == 1 else many or noun + 's'}"


def _width(text: str) -> int:
    return len(strip_ansi(text))


def _pad(text: str, width: int) -> str:
    return text + " " * (width - _width(text))


def _pairs(facts: Facts) -> list[tuple[str, str]]:
    items = facts.items() if isinstance(facts, Mapping) else facts
    return [(label, str(value)) for label, value in items if value not in (None, "")]


# -- what a command says ------------------------------------------------------------


def done(
    title: str,
    facts: Facts = (),
    *,
    next: Next = (),
    took: float | None = None,
    note: str | None = None,
) -> None:
    """The result of a command that worked: what is so now, facts about it, what to do next.

    While the command is at work this waits until its steps are off the screen, and then says
    how long it took, with what ``fact`` and ``then`` added on the way.
    """
    work = current()
    if work is None:
        _result("✓", title, facts, next=next, took=took, note=note, err=False)
        return
    if work.commands > 1:
        detail(title)
        return

    def say() -> None:
        known = {label for label, _ in _pairs(facts)}
        more = [(label, value) for label, value in work.facts if label not in known]
        told = {command for command, _ in next}
        _result(
            "✓",
            title,
            [*_pairs(facts), *more],
            next=[*next, *(item for item in work.next if item[0] not in told)],
            took=work.took() if took is None else took,
            note=note,
            err=False,
        )

    work.after.insert(0, say)


def fact(label: str, value: Any, *, first: bool = False) -> None:
    """A fact for the result of the command at work, from a function that several of them use.

    One that is ``first`` goes above the others, such as the address to open.
    """
    work = current()
    if work is None:
        facts([(label, value)])
    elif (label, str(value)) not in work.facts:
        work.facts.insert(0 if first else len(work.facts), (label, str(value)))


def then(command: str, why: str) -> None:
    """A command to name below the result of the command at work."""
    work = current()
    if work is None:
        what_next([(command, why)])
    elif command not in {known for known, _ in work.next}:
        work.next.append((command, why))


@contextlib.contextmanager
def aside() -> Generator[None]:
    """Do something on the way whose facts and next commands say nothing about the result.

    Such as starting the services again that a backup stopped.
    """
    work = current()
    kept = (list(work.facts), list(work.next)) if work else None
    try:
        yield
    finally:
        if work and kept:
            work.facts[:], work.next[:] = kept


def afterwards(act: Callable[[], Any]) -> None:
    """Do this once the steps are off the screen and the result is said, or now when none are."""
    work = current()
    if work is None:
        act()
    else:
        work.after.append(act)


def attention(
    title: str, facts: Facts = (), *, next: Next = (), note: str | None = None, err: bool = False
) -> None:
    """A result that asks something of the person, such as an approval."""
    if (work := current()) is not None and work.commands > 1:
        detail(title)
        return
    if err and work is not None:
        work.says_why = True
    afterwards(lambda: _result("!", title, facts, next=next, took=None, note=note, err=err))


def failed(title: str, facts: Facts = (), *, next: Next = (), note: str | None = None) -> None:
    """The result of a command that did its work and found a failure. It goes to stderr.

    The command itself ends with an exit code after this, and not with an error.
    """
    if (work := current()) is not None:
        work.says_why = True
    afterwards(lambda: _result("✗", title, facts, next=next, took=None, note=note, err=True))


def item(
    name: str, state: str, *, title: str | None = None, why: str = "", about: str = ""
) -> None:
    """How one of several things is that a command works on side by side, such as an asset.

    ``state`` is ``to come``, ``starting``, ``ready``, ``failed`` or ``skipped``.
    """
    if work := current():
        work.item(name, state, why, title=title, about=about)


def answer(
    symbol: str, title: str, facts: Facts = (), *, next: Next = (), note: str | None = None
) -> None:
    """What a command found out about something that went well (✓) or not (✗)."""
    if (work := current()) is not None and symbol == "✗":
        work.says_why = True
    afterwards(lambda: _result(symbol, title, facts, next=next, took=None, note=note, err=False))


def heading(title: str, note: str | None = None) -> None:
    """The first line of an answer that is no result of a change, such as an asset's name."""
    _say(bold(title) + (f"  {dim(note)}" if note else ""))


def _result(
    symbol: str,
    title: str,
    facts: Facts,
    *,
    next: Next,
    took: float | None,
    note: str | None,
    err: bool,
) -> None:
    if symbol in {"✓", "!"} and not err and _has_a_document():
        return
    aside = "  ".join(
        item for item in (note, seconds(took) if took is not None and took >= 0.5 else None) if item
    )
    first, *more = title.splitlines() or [""]
    if ". " not in first:
        first = first.removesuffix(".")  # One sentence is a heading.
    _say(f"{mark(symbol, err=err)} {bold(first)}" + (f"  {dim(aside)}" if aside else ""), err=err)
    for line in more:
        _say(f"  {_folded(line, 2)}" if line else "", err=err)
    listed = fact_lines(facts)
    if listed:
        _say("", err=err)
        _say("\n".join(listed), err=err)
    what_next(next, err=err)


def fact_lines(facts: Facts, *, indent: int = 2) -> list[str]:
    """Labelled values under each other. A value of several lines keeps to its column."""
    pairs = _pairs(facts)
    width = max((len(label) for label, _ in pairs), default=0)
    lines = []
    for label, value in pairs:
        first, *more = _wrapped(value, indent + width + 3) or [""]
        lines.append(" " * indent + dim(label.ljust(width)) + "   " + first)
        lines += [" " * (indent + width + 3) + line for line in more]
    return lines


def _folded(text: str, lead: int = 0) -> str:
    """A line of which what does not fit goes below its own beginning."""
    if "\n" in text:
        return "\n".join(_folded(part, lead) for part in text.split("\n"))
    body = text.lstrip(" ")
    before = len(text) - len(body)
    room = "\n" + " " * (lead + before)
    return " " * before + room.join(_wrapped(body, lead + before)) if body.strip() else text


def _wrapped(value: str, indent: int) -> list[str]:
    """The lines of a value. A terminal breaks a long one between words, a log keeps it whole."""
    lines = value.splitlines()
    if not at_a_terminal() or strip_ansi(value) != value:
        return lines
    room = max(30, min(shutil.get_terminal_size().columns, 110) - indent)
    return [
        part
        for text in lines
        for part in textwrap.wrap(text, room, break_long_words=False, break_on_hyphens=False)
        or [""]
    ]


def facts(pairs: Facts, *, err: bool = False) -> None:
    """Labelled values, for an answer of its own or below a heading."""
    if _Last.table and any(value is not None for _, value in _pairs(pairs)):
        _say("", err=err)
    for line in fact_lines(pairs):
        _say(line, err=err)


def what_next(commands: Next, *, err: bool = False) -> None:
    """The commands that someone may want now, each with what it does."""
    if not commands:
        return
    _say("", err=err)
    # One long command, such as a path, does not push what the others do off the screen.
    width = max((len(command) for command, _ in commands if len(command) <= 48), default=0)
    for command, why in commands:
        said = f"  {_pad(bold(command), width)}"
        _say(f"{said}   {dim(why)}" if why else said.rstrip(), err=err)


def meanwhile(name: str, about: str = "") -> None:
    """Say what the command does or waits for now, from a function that several of them use.

    That is a step of the command at work, or a line on stderr when no steps are shown.
    """
    if current() is None:
        note(f"{name}: {about}" if about else name, err=True)
        return
    steps.step(name)
    if about:
        steps.part(about)


def waiting(name: str, about: str) -> None:
    """Say what the command waits for, which can take long: a log gets it at once, as a line."""
    meanwhile(name, about)
    if (work := current()) is not None and work._live is None and not work._quiet:
        note(f"{name}: {about}", err=True)


def progress(message: str, *, step: bool = True) -> None:
    """Say what comes next of a longer piece of work that is one step for a page.

    In a terminal it is a step of its own, or with ``step=False`` what the step at hand says.
    ``--json`` gets it on stderr, beside the answer.
    """
    work = current()
    if work is not None and step:
        work.step(message)
    if work is None or not work.at(message):
        steps.part(message.strip())
    if work is None or work.json:
        raw(message, err=True)


def raw(text: str = "", *, err: bool = False, nl: bool = True, color: bool | None = None) -> None:
    """Print as it is: a document, a result for a program, or what another program said."""
    with paused() if _on_screen() else contextlib.nullcontext():
        click.echo(text, err=err, nl=nl, color=color)
    _Last.gap, _Last.table = None, False


def names(words: Iterable[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    *first, last = list(words) or [""]
    return f"{', '.join(first)} and {last}" if first else last


def line(text: str = "", *, symbol: str | None = None, aside: str = "", err: bool = False) -> None:
    """One line of an answer: a sentence, or an item with its symbol."""
    lead = f"  {mark(symbol, err=err)} " if symbol else ""
    said = _folded(text, 4 if symbol else 0)
    last = said.splitlines()[-1] if said else ""
    fits = len(last) + 6 + len(aside) <= shutil.get_terminal_size().columns
    gap = "  " if fits or not at_a_terminal() else "\n    "
    _say(lead + said + (f"{gap}{dim(aside)}" if aside else ""), err=err)


def note(text: str, *, err: bool = False) -> None:
    """Something worth knowing that is not the result."""
    for part in text.splitlines() or [""]:
        _say(dim(part), err=err)


def warning(text: str) -> None:
    """Something that is not as it should be and stops nothing. It goes to stderr."""
    first, *more = text.removeprefix("Warning: ").splitlines() or [""]
    _say(f"{mark('!', err=True)} {_folded(first, 2)}", err=True)
    for part in more:
        _say(f"  {_folded(part, 2)}", err=True)


def detail(text: str) -> None:
    """How a command goes about its work. Only ``--verbose`` shows it."""
    work = _at_work[-1] if _at_work else None
    if work.verbose if work else verbose():
        # For whoever follows a structured run: its result alone is on standard output.
        _say(text, err=work.json if work else _json())
    elif work is not None:
        work.said(text)


def table(
    columns: Sequence[str], rows: Iterable[Sequence[Any]], *, empty: str | None = None
) -> None:
    """A list with a column for each fact. Numbers are at the right of their column.

    The last column is not cut and goes on below itself, so a long text goes there.
    """
    listed = [
        [_cell(value) for value in (*row, *[None] * (len(columns) - len(row)))] for row in rows
    ]
    if not listed:
        if empty:
            _say(empty)
        return
    # A column that says nothing about any of them is not worth its room.
    used = [i for i in range(len(columns)) if i == 0 or any(row[i] != "-" for row in listed)]
    columns, listed = [columns[i] for i in used], [[row[i] for i in used] for row in listed]
    kept = list(zip(*[[_number(v) for v in row] for row in listed], strict=True))
    widths = [
        max(len(name), *(_width(row[index]) for row in listed))
        for index, name in enumerate(columns)
    ]

    def written(cells: Sequence[str]) -> str:
        parts = []
        for index, cell in enumerate(cells):
            room = " " * (widths[index] - _width(cell))
            if index == len(cells) - 1 and index:
                at = sum(widths[:-1]) + 2 * index
                cell = ("\n" + " " * at).join(_wrapped(cell, at)) or cell
            parts.append(room + cell if all(kept[index]) else cell + room)
        return "  ".join(parts).rstrip()

    _say(dim(written(columns)))
    for row in listed:
        _say(written(row))
    _Last.table = True


def _cell(value: Any) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return f"{value:,}"
    return " ".join(str(value).split("\n"))


def _number(cell: str) -> bool:
    plain = strip_ansi(cell).replace(",", "")
    return plain == "-" or plain.replace(".", "", 1).isdigit()


# -- a failure ----------------------------------------------------------------------


def failure(exc: click.ClickException, file: IO[Any] | None = None) -> None:
    """Show an error that ends a command: what is wrong, what is known, what to run."""
    summary, details, run = parts_of(exc)
    if summary.partition(" ")[0] in _BEGINS_A_SENTENCE:
        summary = summary[0].upper() + summary[1:]
    if file is not None:
        # Someone else's stream: click's own way, without a look.
        click.echo(f"{summary}\n" + "\n".join(details), file=file)
        return
    said = "\n".join([summary, *details]) if details else summary
    commands = [(run, "")] if run else []
    ctx = getattr(exc, "ctx", None)
    if not run and isinstance(exc, click.UsageError) and ctx is not None:
        flag = ctx.help_option_names[-1] if ctx.help_option_names else "--help"
        commands = [(f"{ctx.command_path} {flag}", "see how to use it")]
    _result("✗", said, (), next=commands, took=None, note=None, err=True)


def parts_of(exc: Exception) -> tuple[str, list[str], str | None]:
    """What an error says is wrong, what else it says, and the command that it names."""
    said = exc.format_message() if isinstance(exc, click.ClickException) else str(exc)
    message = said.removeprefix("Error: ").strip()
    run = None
    steps_after = getattr(exc, "next_steps", None) or []
    if steps_after:
        run = str(steps_after[0].get("command") or "") or None
        message = message.removesuffix(f"Run: {run}").rstrip()
    first, *more = message.splitlines() or [""]
    while more and not more[0].strip():
        more.pop(0)
    return first, more, run


# -- while a command works ----------------------------------------------------------


@dataclass
class _Row:
    name: str
    title: str
    state: Literal["to come", "now", "worked", "failed", "stopped", "skipped"] = "to come"
    began: float | None = None
    ended: float | None = None
    about: str = ""
    # What it came to, for one that worked, such as how many rows it wrote.
    result: str = ""
    # A step whose services are listed themselves says nothing more.
    has_parts: bool = False
    is_service: bool = False
    printed: bool = False

    def took(self) -> float | None:
        return None if self.began is None else (self.ended or time.monotonic()) - self.began


@dataclass
class Work:
    """The steps of a command that is at work."""

    title: str
    began: float = field(default_factory=time.monotonic)
    rows: list[_Row] = field(default_factory=list)
    _live: Any = None
    _quiet: bool = False
    # After a failure the list keeps what went wrong, and not that the rest stopped again.
    _puts_back: bool = False
    _back_at_it: bool = False
    facts: list[tuple[str, str]] = field(default_factory=list)
    next: list[tuple[str, str]] = field(default_factory=list)
    after: list[Callable[[], Any]] = field(default_factory=list)
    # Asked once: a thread that follows the work has no command to ask.
    verbose: bool = field(default_factory=lambda: verbose())
    json: bool = field(default_factory=lambda: _json())
    # The result says why it failed, so the last lines are not needed for that.
    says_why: bool = False
    # How many commands are at work on it: one can run another, whose result is only a detail.
    commands: int = 1
    _said: deque[str] = field(default_factory=lambda: deque(maxlen=_KEPT_LINES))
    _lock: Any = field(default_factory=threading.RLock)

    def took(self) -> float:
        """How long the command is at work, in seconds."""
        return time.monotonic() - self.began

    def waited(self, took: float) -> None:
        """Leave out of every time how long a person took to answer."""
        with self._lock:
            self.began += took
            for row in self.rows:
                if row.state == "now" and row.began is not None:
                    row.began += took

    def expect(self, services: Iterable[str]) -> None:
        """Say which services come, by name, so that the list shows them before they begin."""
        with self._lock:
            known = {row.name for row in self.rows if row.is_service}
            self.rows += [
                _Row(name, service_title(name), is_service=True)
                for name in services
                if name not in known
            ]

    def step(self, name: str) -> None:
        """Begin a step, which ends the one before."""
        with self._lock:
            now = self._now()
            if now is not None and (now.name == name or self._puts_back and self._back_at_it):
                return
            self._back_at_it = self._puts_back
            self._end("worked")
            row = next(
                (row for row in self.rows if row.name == name and row.state == "to come"), None
            )
            if row is None:
                row = _Row(name, _SHORT.get(name, name.rstrip(".")))
                self.rows.append(row)
            row.state, row.began = "now", time.monotonic()
            self._said.clear()

    def at(self, name: str) -> bool:
        """Whether that is the step at hand."""
        now = self._now()
        return now is not None and now.name.rstrip(".") == name.strip().rstrip(".")

    def said(self, text: str) -> None:
        """Keep what the step at hand printed, in case it fails."""
        self._said.extend(strip_ansi(part).rstrip() for part in text.splitlines() if part.strip())

    def failed(self, why: str = "") -> None:
        """Say that the step at hand failed."""
        with self._lock:
            now = self._now()
            if now is not None and why:
                now.about = why
            self._end("failed")

    def draw(self) -> None:
        """Put the steps on the screen, below what is there.

        Always anew: one that starts again takes away the lines above it first.
        """
        from rich.console import Console
        from rich.live import Live

        self._live = Live(
            self,
            console=Console(
                no_color=color_disabled(), highlight=False, force_terminal=at_a_terminal() or None
            ),
            transient=True,
            refresh_per_second=8,
        )
        self._live.start(refresh=True)

    def over(self) -> None:
        """End the last step of a command that worked, and part the steps from its result."""
        with self._lock:
            self._end("worked")
        _part_from_steps()

    def _now(self) -> _Row | None:
        return next(
            (row for row in reversed(self.rows) if row.state == "now" and not row.is_service), None
        )

    def _end(self, state: Literal["worked", "failed", "stopped"]) -> None:
        for row in self.rows:
            if row.state == "now" and (not row.is_service or state != "worked"):
                row.state, row.ended = state, time.monotonic()
                self._print(row)

    def item(
        self, name: str, state: str, why: str = "", *, title: str | None = None, about: str = ""
    ) -> None:
        """Say how a service is, or another thing of which several are worked on at once."""
        with self._lock:
            row = next((row for row in self.rows if row.is_service and row.name == name), None)
            if row is None:
                row = _Row(name, title or service_title(name), is_service=True)
                self.rows.append(row)
                for other in self.rows:
                    if other.state in {"worked", "failed"}:
                        self._print(other)
            if state == "to come":
                return
            if parent := self._now():
                parent.has_parts = True
            now = time.monotonic()
            if state in {"downloading", "starting", "stopping"}:
                if row.state != "now":
                    # A container stops and is then removed, which is one line.
                    row.began, row.printed = now, row.printed and state == "stopping"
                row.state, row.ended = "now", None
                row.about = why or ("" if state == "starting" else state)
            else:
                row.began = row.began or now
                row.state = state if state in {"failed", "skipped"} else "worked"
                row.ended = now
                row.about, row.result = why, about
                self._print(row)

    def noted(self, what: str, fields: Mapping[str, Any]) -> None:
        """Take over what the command notes for a page that follows it."""
        match what:
            case "step":
                self.step(fields["name"])
            case "part" if now := self._now():
                now.about = fields["about"]
            case "failed":
                self.failed()
                self._puts_back = True
            case "worked":
                with self._lock:
                    self._end("worked")
            case "said":
                detail(fields["text"].rstrip("\n"))
            case "service" if not self._puts_back:
                self.item(fields["name"], fields["state"], fields.get("why") or "")
            case "fetched" if now := self._now():
                whole = f" of {_bytes(fields['total'])}" if fields["total"] else ""
                now.about = f"downloaded {_bytes(fields['done'])}{whole}"

    def shown(self, *, over: bool = False) -> list[_Row]:
        """The rows to list: a step that took no time and one shown by its services are not."""
        a_service_failed = any(row.is_service and row.state == "failed" for row in self.rows)
        return [
            row
            for row in self.rows
            if not (row.has_parts and (row.state != "failed" or a_service_failed))
            and not (over and row.state == "to come")
            and (row.is_service or row.state != "worked" or (row.took() or 0) >= 0.2)
        ]

    def _print(self, row: _Row) -> None:
        """Without a terminal to draw on, a step is one line when it ends."""
        if self._quiet or self._live is not None or row.printed or row not in self.shown():
            return
        if len(self.rows) == 1 and row.is_service and not self.verbose:
            return  # The only one: the result says how it went, or a next one prints it.
        row.printed = True
        for text in _row_lines(row, self._column(), timed=self._timed(), err=False):
            _say(text)

    def _column(self) -> int:
        # Without a terminal the first steps are printed before the others are known.
        return max([0 if self._live else 12, *(len(row.title) for row in self.shown())])

    def _timed(self) -> bool:
        return any(_shows_time(row) for row in self.rows if self._live or row.state != "now")

    def lines(self, *, over: bool = False) -> list[str]:
        """The list as it stands."""
        with self._lock:
            rows, width = self.shown(over=over), self._column()
            return [
                text
                for row in rows
                for text in _row_lines(row, width, timed=self._timed(), err=False)
            ]

    def __rich__(self) -> Any:
        from rich.console import Group
        from rich.text import Text

        head = Text.from_ansi(bold(self.title) + "  " + dim(seconds(self.took())))
        room = max(5, shutil.get_terminal_size().lines - 3)
        listed = [
            Text.from_ansi(text, no_wrap=True, overflow="ellipsis") for text in _fitting(self, room)
        ]
        return Group(head, *listed)


def _fitting(work: Work, room: int) -> list[str]:
    """The list, or of a long one what is at work and what failed, with a count of the rest."""
    lines = work.lines()
    if len(lines) <= room:
        return lines
    rows = work.shown()
    now = [row for row in rows if row.state in {"failed", "now"}][-(room - 1) :]
    width = max((len(row.title) for row in now), default=0)
    worked, to_come = (sum(row.state == state for row in rows) for state in ("worked", "to come"))
    return [
        *(text for row in now for text in _row_lines(row, width, timed=work._timed(), err=False)),
        "  " + dim(f"{worked:,} done, {to_come:,} to come"),
    ]


def service_title(name: str) -> str:
    """What a service is called in a list of steps: what it is for, before what it is."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    # A list is no reason to fail, and a project can run a service that no package brings.
    with contextlib.suppress(Exception):
        if service := ServiceDiscovery().discover().get(name):
            return service.label
    return name


def _bytes(number: int) -> str:
    return f"{number / 1e9:.1f} GB" if number >= 1e9 else f"{number / 1e6:.0f} MB"


def _shows_time(row: _Row) -> bool:
    took = row.took()
    return took is not None and (took >= 0.5 or row.state == "now")


def _row_lines(row: _Row, width: int, *, timed: bool, err: bool) -> list[str]:
    symbol = {"now": "●", "worked": "✓", "failed": "✗"}.get(row.state, "·")
    took = row.took()
    lead = f"  {mark(symbol, err=err)} "
    if row.state == "to come":
        return [lead + dim(row.title)]
    text = lead + _pad(row.title, width)
    if took is not None and _shows_time(row):
        text += "   " + dim(seconds(took).rjust(6))
    elif timed and (row.result or row.about):
        text += " " * 9  # What follows lines up with the rows that took time.
    if row.state == "worked":
        text += f"   {dim(row.result)}" if row.result else ""
    elif row.about and row.about != row.name:
        text += "   " + (row.about if row.state == "failed" else dim(row.about))
    return [text.rstrip()]


_at_work: list[Work] = []


def current() -> Work | None:
    """The work that is shown now, for a function that several commands use."""
    return _at_work[0] if _at_work else None


def _draws() -> bool:
    return (
        at_a_terminal()
        and os.environ.get("TERM") != "dumb"
        and not os.environ.get("CI")
        and _can_write("●✓", sys.stdout)
    )


@contextlib.contextmanager
def working(title: str) -> Generator[Work]:
    """Show the steps of what happens inside, as ``steps.step`` and others name them.

    Inside other work it adds to that. The steps go away when all worked. One that failed
    stays, and so do the last lines that it printed, before the error itself.
    """
    if _at_work:
        _at_work[0].commands += 1
        try:
            yield _at_work[0]
        finally:
            _at_work[0].commands -= 1
        return
    work = Work(title, _quiet=_json())
    _at_work.append(work)
    steps.listeners.append(work.noted)
    if not work._quiet and not work.verbose and _draws():
        work.draw()
    elif not work._quiet:
        _say(bold(title))
    _Last.wrote = False
    try:
        try:
            yield work
        finally:
            if work._live is not None:
                work._live.stop()
        work.over()
    except BaseException as exc:
        _over(work, exc)
        if not isinstance(exc, (click.exceptions.Exit, SystemExit)):
            work.after.clear()
        raise
    finally:
        steps.listeners.remove(work.noted)
        _at_work.remove(work)
        for act in work.after:
            act()


def while_working(title: Callable[..., str | None]) -> Callable[[Callable], Callable]:
    """Give a command its steps: ``title`` gets the command's options and says what it does.

    Without a title, such as for a command that only looks this time, there are none.
    """

    def decorate(command: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(command)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if (said := title(**kwargs)) is None:
                return command(*args, **kwargs)
            with working(said):
                return command(*args, **kwargs)

        return wrapper

    return decorate


def leave() -> None:
    """Take the steps off the screen for good, for a command that ends its process at once."""
    if (work := current()) is not None and work._live is not None:
        work._live.stop()
        work._live = None
        work._quiet = True


def _part_from_steps() -> None:
    """What stays above the result, such as the steps without a terminal, is parted from it."""
    if _Last.wrote:
        _say("")


def _telling(lines: Iterable[str]) -> list[str]:
    """Of what a failed step printed, the last lines, or what broke the build of an image.

    BuildKit prints that between two rulers, and then the file and the whole command again.
    """
    listed = list(lines)
    begun = [at for at, text in enumerate(listed) if text.startswith(" > [")]
    if begun:
        broke = listed[begun[-1] + 1 :]
        ruler = next((at for at, text in enumerate(broke) if set(text) == {"-"}), None)
        if ruler:
            listed = broke[:ruler]
    return listed[-_LAST_LINES:]


def _over(work: Work, exc: BaseException) -> None:
    """Leave the steps on the screen, and what the one that failed printed."""
    cancelled = isinstance(exc, (KeyboardInterrupt, click.Abort, EOFError))
    if isinstance(exc, (click.exceptions.Exit, SystemExit)):
        code = getattr(exc, "exit_code", getattr(exc, "code", 0))
        if not code:
            work.over()
            return
    with work._lock:
        # A command that looked and says what it found did not fail at its last step.
        found = work.says_why and isinstance(exc, (click.exceptions.Exit, SystemExit))
        work._end("stopped" if cancelled else "worked" if found else "failed")
        if verbose():
            return
        if work._quiet:
            _say("\n".join(_telling(work._said)), err=True)
            return
        rows = work.shown(over=True)
        if len(rows) == 1 and rows[0].is_service:
            rows = []  # What failed is the whole of it, and is said below.
        if work._live is not None and rows:
            _say(bold(work.title))
            _say("\n".join(work.lines(over=True)))
        said = work._said and not cancelled and not work.says_why
        if said:
            _say("", err=True)
            for text in _telling(work._said):
                _say(dim(f"    {text}"), err=True)
        if rows or said:
            _say("", err=True)


@contextlib.contextmanager
def paused() -> Generator[None]:
    """Take the steps off the screen, for a question or for a program that needs it."""
    work = _at_work[0] if _at_work else None
    began = time.monotonic()
    live = work._live if work else None
    drawn = live is not None and live.is_started
    if live is not None and drawn:
        live.stop()
    try:
        yield
    finally:
        if work is not None and drawn:
            work.draw()
        if work is not None:
            work.waited(time.monotonic() - began)
