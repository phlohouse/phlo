"""Five-field cron expressions: validation and next/previous run times.

Only the standard syntax every cron understands is accepted (``*``, numbers,
``a-b`` ranges, ``/n`` steps and comma lists; ``@hourly``, ``@daily``,
``@weekly`` and ``@monthly`` as shorthands), so the same expression means the
same thing in phlo.yaml, a crontab and the schedule status.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

_FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day of month", 1, 31), ("month", 1, 12))
_DOW = ("day of week", 0, 7)
_SHORTHANDS = {
    "@hourly": "0 * * * *",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@weekly": "0 0 * * 0",
    "@monthly": "0 0 1 * *",
}
# Five years of minutes bounds every search; a valid expression always matches sooner.
_SEARCH_LIMIT = timedelta(days=366 * 5)


class CronError(ValueError):
    """The expression is not a five-field cron schedule."""


@dataclass(frozen=True, slots=True)
class CronSchedule:
    """A parsed schedule; times are naive local wall-clock times, as cron uses."""

    expression: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Sunday
    any_day: bool
    any_weekday: bool

    def matches(self, moment: datetime) -> bool:
        """Return whether cron would run at ``moment`` (seconds ignored)."""
        if (
            moment.minute not in self.minutes
            or moment.hour not in self.hours
            or moment.month not in self.months
        ):
            return False
        day_ok = moment.day in self.days
        weekday_ok = (moment.isoweekday() % 7) in self.weekdays
        # Classic cron: when both day fields are restricted, either may match.
        if self.any_day:
            return weekday_ok
        if self.any_weekday:
            return day_ok
        return day_ok or weekday_ok

    def next_after(self, moment: datetime) -> datetime:
        """The first run strictly after ``moment``."""
        candidate = moment.replace(second=0, microsecond=0) + timedelta(minutes=1)
        return self._search(candidate, timedelta(minutes=1))

    def previous_at_or_before(self, moment: datetime) -> datetime:
        """The latest run at or before ``moment``."""
        return self._search(moment.replace(second=0, microsecond=0), timedelta(minutes=-1))

    def _search(self, start: datetime, step: timedelta) -> datetime:
        candidate = start
        limit = start + (_SEARCH_LIMIT if step > timedelta(0) else -_SEARCH_LIMIT)
        while (candidate <= limit) if step > timedelta(0) else (candidate >= limit):
            if candidate.month not in self.months:
                candidate = _skip_month(candidate, forward=step > timedelta(0))
                continue
            if self.matches(candidate):
                return candidate
            if candidate.hour not in self.hours:
                candidate = _skip_hour(candidate, forward=step > timedelta(0))
                continue
            candidate += step
        raise CronError(f"{self.expression!r} never runs")


def _skip_hour(moment: datetime, *, forward: bool) -> datetime:
    base = moment.replace(minute=0)
    return base + timedelta(hours=1) if forward else base - timedelta(minutes=1)


def _skip_month(moment: datetime, *, forward: bool) -> datetime:
    first = moment.replace(day=1, hour=0, minute=0)
    if forward:
        return (first + timedelta(days=32)).replace(day=1)
    return first - timedelta(minutes=1)


def _parse_field(text: str, name: str, low: int, high: int) -> tuple[frozenset[int], bool]:
    values: set[int] = set()
    for part in text.split(","):
        if not part:
            raise CronError(f"empty {name} entry in {text!r}")
        body, _, step_text = part.partition("/")
        step = 1
        if step_text:
            if not step_text.isdigit() or int(step_text) < 1:
                raise CronError(f"bad {name} step in {part!r}")
            step = int(step_text)
        if body == "*":
            start, end = low, high
        elif "-" in body:
            first, _, last = body.partition("-")
            if not first.isdigit() or not last.isdigit():
                raise CronError(f"bad {name} range {part!r}")
            start, end = int(first), int(last)
        elif body.isdigit():
            start = int(body)
            end = high if step_text else start
        else:
            raise CronError(f"bad {name} value {part!r} (names are not supported; use numbers)")
        if start < low or end > high or start > end:
            raise CronError(f"{name} {part!r} is outside {low}-{high}")
        values.update(range(start, end + 1, step))
    return frozenset(values), text == "*"


def parse(expression: str) -> CronSchedule:
    """Parse ``expression`` or raise CronError naming what is wrong."""
    text = " ".join(str(expression).split())
    text = _SHORTHANDS.get(text, text)
    fields = text.split(" ")
    if len(fields) != 5:
        raise CronError(
            f"{expression!r} is not a cron schedule: use five fields "
            "(minute hour day-of-month month day-of-week), e.g. '0 2 * * *'"
        )
    parsed = [_parse_field(value, *spec) for value, spec in zip(fields[:4], _FIELDS, strict=True)]
    weekdays, any_weekday = _parse_field(fields[4], *_DOW)
    weekdays = frozenset(day % 7 for day in weekdays)
    return CronSchedule(
        expression=text,
        minutes=parsed[0][0],
        hours=parsed[1][0],
        days=parsed[2][0],
        months=parsed[3][0],
        weekdays=weekdays,
        any_day=parsed[2][1],
        any_weekday=any_weekday,
    )
