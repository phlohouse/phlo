"""What each service normally writes, learned from its own output.

A line of service output is rarely interesting by itself. What is interesting
is a kind of line the service has never written before, a service that writes
far more than it usually does, or a regular line (a heartbeat, a sensor tick)
that has gone missing. None of those can be seen by reading lines; all three
fall out of a small record of what is normal.

While a project's services are up, the background recorder reads each
container's new output every half minute and folds it into one file per
service, ``.phlo/runs/normal/<service>.json``. The output itself is not kept, only its
shapes: each line is reduced to a template (numbers and ids removed) and the
file holds, per template, how often it was seen, when first and last, how
far apart and how evenly spaced its sightings are, and one example line (the
first seen) so a finding can be shown in the service's own words. It also holds how many lines the
service wrote in each ten minutes of the last few days.

Nothing here names a service. Every service is learned the same way.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

# A service must have been watched this long before anything it writes is
# called new, and this much longer before a line that is not a warning or an
# error is: rare but ordinary lines (a checkpoint, a compaction) take days to
# have all been seen once.
LEARNING = timedelta(hours=1)
SETTLED = timedelta(days=1)
# A regular line is one seen at least this often, at steady intervals.
_REGULAR_SIGHTINGS = 20
# ... over at least this long, so a burst of activity is not taken for a rhythm.
_REGULAR_FOR = timedelta(hours=1)
_REGULAR_EVERY = timedelta(minutes=10)
# ... whose sightings stray from their usual spacing by no more than this share.
_REGULAR_SPREAD = 0.5
_MISSING_AFTER_GAPS = 5.0
_MISSING_AT_LEAST = timedelta(minutes=2)
# How fast the usual spacing follows new sightings, and how far one silence
# may pull it: an outage must not teach that long silences are normal.
_SPACING_WEIGHT = 0.1
_SPACING_CLIP = 5.0
# How much more than its busiest earlier hour a service must write to be noisy.
_NOISY_TIMES = 3.0
_NOISY_AT_LEAST = 200
_NOISY_HOURS_KNOWN = 6

_TEMPLATES_KEPT = 3000
_TEMPLATE_LENGTH = 160
_SAMPLE_LENGTH = 300
_BUCKET_MINUTES = 10
_BUCKETS_KEPT = 3 * 24 * 60 // _BUCKET_MINUTES

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_LEADING_TIME = re.compile(
    r"^\s*\[?\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?\]?\s*"
    r"|^\s*\[?\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\]?\s*"
)
_UUID = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE
)
_HEX = re.compile(r"\b(?:0x)?[0-9a-f]{8,}\b", re.IGNORECASE)
_MIXED = re.compile(r"\b(?=[A-Za-z_-]*\d)(?=[\d_-]*[A-Za-z])[A-Za-z0-9_-]{12,}\b")
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_SPACE = re.compile(r"\s+")
_MESSAGE_FIELDS = ("message", "msg", "event", "error")
_LEVEL_FIELDS = ("level", "severity", "lvl")


_ERROR = re.compile(
    r"\b(ERROR|FATAL|CRITICAL|SEVERE|PANIC)\b",
)
_CRASHED = re.compile(r"Traceback \(most recent call last\)|OutOfMemoryError|Out of memory")
_WARN = re.compile(r"\b(WARN|WARNING)\b", re.IGNORECASE)


# The first level a line names is its own; one further on is in what it says.
_NAMED = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|FATAL|CRITICAL|SEVERE|PANIC)\b")
# So is one it gives in a field of its own, as in ``level=info`` or ``"level": "info"``.
_STATED = re.compile(
    r"(?:\b(?:level|lvl|severity)=\"?|\"(?:level|lvl|severity)\"\s*:\s*\")([a-z]+)", re.IGNORECASE
)
_LEVELS: dict[str, str | None] = {
    **dict.fromkeys(("TRACE", "DEBUG", "INFO", "NOTICE"), None),
    **dict.fromkeys(("WARN", "WARNING"), "warn"),
    **dict.fromkeys(("ERR", "ERROR", "FATAL", "CRITICAL", "SEVERE", "PANIC"), "error"),
}


def level_of(text: str) -> str | None:
    """``error`` or ``warn`` when a service's line reads as one, else None."""
    text = _ANSI.sub("", text)
    if _CRASHED.search(text):
        return "error"
    named = [found for pattern in (_STATED, _NAMED) if (found := pattern.search(text))]
    for found in sorted(named, key=re.Match.start):
        if found[1].upper() in _LEVELS:
            return _LEVELS[found[1].upper()]
    if _ERROR.search(text):
        return "error"
    if _WARN.search(text):
        return "warn"
    return None


def store_dir(root: Path) -> Path:
    """Where the learned files live, given the journal directory."""
    return root.parent / "normal"


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_time(moment: str) -> datetime | None:
    """A timestamp as a runtime or the journal writes it, or ``None``."""
    text = moment.strip().replace("Z", "+00:00")
    # Runtimes write nanoseconds; Python reads at most microseconds.
    text = re.sub(r"(\.\d{6})\d+", r"\1", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _bucket(moment: datetime) -> str:
    moment = moment.astimezone(UTC)
    minute = moment.minute - moment.minute % _BUCKET_MINUTES
    return moment.replace(minute=minute, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M")


def _structured(text: str) -> tuple[str, str | None] | None:
    """The message and level of a line written as one JSON object."""
    if not text.startswith("{"):
        return None
    try:
        record = json.loads(text)
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    message = next(
        (str(record[name]) for name in _MESSAGE_FIELDS if isinstance(record.get(name), str)), None
    )
    if message is None:
        return None
    level = next(
        (str(record[name]) for name in _LEVEL_FIELDS if isinstance(record.get(name), str)), None
    )
    return message, level


def reduce(text: str) -> tuple[str, str, str | None]:
    """A line as ``(template, readable text, level)``.

    The template is the line with its timestamp, ids and numbers removed, so
    two lines that say the same thing about different things compare equal.
    """
    clean = _ANSI.sub("", text).strip()
    level = level_of(clean)
    structured = _structured(clean)
    if structured is not None:
        clean, stated = structured
        if stated and stated.upper() in _LEVELS:
            level = _LEVELS[stated.upper()]
    readable = _LEADING_TIME.sub("", clean, count=1).strip()
    shape = _UUID.sub("ID", readable)
    shape = _MIXED.sub("ID", _HEX.sub("ID", shape))
    shape = _SPACE.sub(" ", _NUMBER.sub("N", shape)).strip()
    return shape[:_TEMPLATE_LENGTH], readable[:_SAMPLE_LENGTH], level


@dataclass
class Seen:
    """One kind of line a service writes."""

    count: int = 0
    first: str = ""
    last: str = ""
    # The usual time between two sightings, in seconds, and how far sightings
    # usually stray from it. Both follow recent sightings.
    every: float = 0.0
    spread: float = 0.0
    level: str | None = None
    sample: str = ""
    # Whether it goes on from the line before it, as a stack trace does.
    part: bool = False

    def space(self, gap: float) -> None:
        """Fold the time since the last sighting into the usual spacing."""
        if gap < 0:
            return
        if self.every <= 0 and self.spread <= 0 and self.count <= 1:
            self.every = gap
            return
        gap = min(gap, _SPACING_CLIP * self.every) if self.every > 0 else gap
        self.spread += _SPACING_WEIGHT * (abs(gap - self.every) - self.spread)
        self.every += _SPACING_WEIGHT * (gap - self.every)

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for the file."""
        return {
            "n": self.count,
            "first": self.first,
            "last": self.last,
            "every": round(self.every, 2),
            "spread": round(self.spread, 2),
            "level": self.level,
            "sample": self.sample,
            **({"part": True} if self.part else {}),
        }


@dataclass
class Normal:
    """What is known about one service's output."""

    service: str
    # The time of the oldest line read: how far back the knowledge goes.
    since: str = ""
    # Per container, the time of the newest line read.
    read_to: dict[str, str] = field(default_factory=dict)
    lines: int = 0
    buckets: dict[str, int] = field(default_factory=dict)
    templates: dict[str, Seen] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for the file."""
        return {
            "service": self.service,
            "since": self.since,
            "read_to": self.read_to,
            "lines": self.lines,
            "buckets": self.buckets,
            "templates": {shape: seen.to_dict() for shape, seen in self.templates.items()},
        }

    def learn(self, container: str, lines: Iterable[tuple[str, str]], *, up_since: str = "") -> int:
        """Fold ``(time, text)`` lines, oldest first, into what is known.

        ``up_since`` is when the container last started: a silence that spans
        a restart says nothing about how regular a line is.
        """
        cursor = parse_time(self.read_to.get(container, "")) if container in self.read_to else None
        restarted = parse_time(up_since) if up_since else None
        taken = 0
        for at, text in lines:
            moment = parse_time(at)
            if moment is None or (cursor is not None and moment <= cursor):
                continue
            shape, readable, level = reduce(text)
            if not shape:
                continue
            stamp = _stamp(moment)
            seen = self.templates.get(shape)
            if seen is None:
                # An indented line belongs to the one before it, as in a stack trace.
                part = _ANSI.sub("", text)[:1].isspace()
                seen = self.templates[shape] = Seen(
                    first=stamp, level=level, sample=readable, part=part
                )
            else:
                previous = parse_time(seen.last)
                if previous is not None and (restarted is None or previous >= restarted):
                    seen.space((moment - previous).total_seconds())
                if level in {"error", "warn"} and seen.level != "error":
                    seen.level = level
            seen.count += 1
            seen.last = max(seen.last, stamp)
            if not self.since or stamp < self.since:
                self.since = stamp
            bucket = _bucket(moment)
            self.buckets[bucket] = self.buckets.get(bucket, 0) + 1
            self.lines += 1
            # Kept to the microsecond: a rounded cursor would let the last
            # line through again on the next read.
            self.read_to[container] = moment.astimezone(UTC).isoformat()
            cursor = moment
            taken += 1
        if taken:
            self._trim()
        return taken

    def _trim(self) -> None:
        if len(self.buckets) > _BUCKETS_KEPT:
            for name in sorted(self.buckets)[: len(self.buckets) - _BUCKETS_KEPT]:
                del self.buckets[name]
        if len(self.templates) > _TEMPLATES_KEPT:
            oldest = sorted(self.templates, key=lambda shape: self.templates[shape].last)
            for shape in oldest[: len(self.templates) - _TEMPLATES_KEPT]:
                del self.templates[shape]

    # -- questions -------------------------------------------------------------

    def learning(self, now: datetime) -> bool:
        """Whether the service has been watched for too short a time to judge."""
        since = parse_time(self.since) if self.since else None
        return since is None or now - since < LEARNING

    def lines_between(self, start: datetime, end: datetime) -> int:
        """About how many lines the service wrote between two moments."""
        first, last = _bucket(start), _bucket(end)
        return sum(count for name, count in self.buckets.items() if first <= name <= last)

    def new(self, start: datetime) -> list[tuple[str, Seen]]:
        """Kinds of line first written since ``start``, by a service known before it."""
        since = parse_time(self.since) if self.since else None
        if since is None or start - since < LEARNING:
            # Lines from the service's first hour of being watched are all new.
            start = max(start, (since or start) + LEARNING)
        floor = _stamp(start)
        # Until every ordinary line has had time to turn up, only problems count.
        settled = _stamp(since + SETTLED) if since is not None else "9"
        found = [
            (shape, seen)
            for shape, seen in self.templates.items()
            if seen.first >= floor and (seen.first >= settled or seen.level in {"error", "warn"})
        ]
        order = {"error": 0, "warn": 1}
        return sorted(found, key=lambda item: (order.get(item[1].level or "", 2), item[1].first))

    def missing(self, now: datetime, *, up_since: str = "") -> list[tuple[Seen, float, float]]:
        """Regular lines that have gone quiet, as ``(line, usual seconds, silent seconds)``."""
        found = []
        started = parse_time(up_since) if up_since else None
        for seen in self.templates.values():
            if seen.count < _REGULAR_SIGHTINGS:
                continue
            first, last = parse_time(seen.first), parse_time(seen.last)
            if first is None or last is None or last - first < _REGULAR_FOR:
                continue
            usual = seen.every
            if not 0 < usual <= _REGULAR_EVERY.total_seconds():
                continue
            if seen.spread > _REGULAR_SPREAD * usual:
                continue
            # A service that has just come back is given time to settle.
            quiet_from = max(last, started) if started is not None else last
            silent = (now - quiet_from).total_seconds()
            allowed = max(_MISSING_AFTER_GAPS * usual, _MISSING_AT_LEAST.total_seconds())
            if silent > allowed:
                found.append((seen, usual, (now - last).total_seconds()))
        return sorted(found, key=lambda item: item[2])

    def noisy(self, start: datetime, end: datetime) -> tuple[int, int, int] | None:
        """``(lines an hour now, usual low, usual high)`` when far above normal."""
        hours: dict[str, int] = {}
        floor = _bucket(start)
        for name, count in self.buckets.items():
            if name < floor:
                hours[name[:13]] = hours.get(name[:13], 0) + count
        # The hour the window starts in is partly inside it, so it is not history.
        hours.pop(floor[:13], None)
        if len(hours) < _NOISY_HOURS_KNOWN:
            return None
        span = max((end - start).total_seconds() / 3600, _BUCKET_MINUTES / 60)
        rate = int(self.lines_between(start, end) / span)
        low, high = min(hours.values()), max(hours.values())
        if rate > high * _NOISY_TIMES and rate - high >= _NOISY_AT_LEAST:
            return rate, low, high
        return None


def _path(root: Path, service: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in service) or "service"
    return store_dir(root) / f"{safe}.json"


def _seen(raw: Mapping[str, Any]) -> Seen:
    return Seen(
        count=int(raw.get("n") or 0),
        first=str(raw.get("first") or ""),
        last=str(raw.get("last") or ""),
        every=float(raw.get("every") or 0.0),
        spread=float(raw.get("spread") or 0.0),
        level=raw.get("level") if isinstance(raw.get("level"), str) else None,
        sample=str(raw.get("sample") or ""),
        part=bool(raw.get("part")),
    )


def load(root: Path, service: str) -> Normal:
    """What is known about a service, or an empty record."""
    try:
        raw = json.loads(_path(root, service).read_text())
    except (OSError, ValueError):
        return Normal(service=service)
    if not isinstance(raw, dict):
        return Normal(service=service)
    templates = raw.get("templates") if isinstance(raw.get("templates"), dict) else {}
    buckets = raw.get("buckets") if isinstance(raw.get("buckets"), dict) else {}
    read_to = raw.get("read_to") if isinstance(raw.get("read_to"), dict) else {}
    return Normal(
        service=service,
        since=str(raw.get("since") or ""),
        read_to={str(name): str(at) for name, at in read_to.items()},
        lines=int(raw.get("lines") or 0),
        buckets={str(name): int(count) for name, count in buckets.items()},
        templates={
            str(shape): _seen(seen) for shape, seen in templates.items() if isinstance(seen, dict)
        },
    )


def save(root: Path, normal: Normal) -> None:
    """Write a service's record in one step, so a reader never sees half of it."""
    path = _path(root, normal.service)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(normal.to_dict(), separators=(",", ":")))
    temporary.replace(path)


def known_services(root: Path) -> list[str]:
    """The services that have a learned record."""
    found = []
    with contextlib.suppress(OSError):
        for path in sorted(store_dir(root).glob("*.json")):
            with contextlib.suppress(OSError, ValueError):
                record = json.loads(path.read_text())
                name = record.get("service") if isinstance(record, dict) else None
                if isinstance(name, str) and name:
                    found.append(name)
    return found
