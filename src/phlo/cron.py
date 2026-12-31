"""Five-field cron expressions: validation and next/previous run times.

Only the standard syntax every cron understands is accepted (``*``, numbers,
``a-b`` ranges, ``/n`` steps and comma lists; ``@hourly``, ``@daily``,
``@weekly`` and ``@monthly`` as shorthands), so the same expression means the
same thing in phlo.yaml, a crontab and the schedule status.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo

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
# Longer than any clock change, so a search started this far off cannot miss a run.
_CLOCK_CHANGE = timedelta(hours=3)


_LONGEST_MONTH = {month: calendar.monthrange(2024, month)[1] for month in range(1, 13)}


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

    def next_instant(self, after: datetime, zone: tzinfo) -> datetime:
        """The first run strictly after ``after`` on the clock of ``zone``, in UTC.

        When the clocks change, a run at a time that is skipped starts right after
        the gap, and a run at a time that comes twice starts the second time. A
        schedule for every hour keeps to every real hour.
        """
        local, margin = _on_clock(after, zone)
        wall = self.next_after(local - margin)
        found: datetime | None = None
        while True:
            for moment in self._instants(wall, zone):
                if moment > after and (found is None or moment < found):
                    found = moment
            if found is not None and wall >= local + margin:
                return found
            wall = self.next_after(wall)

    def latest_instant(self, at: datetime, zone: tzinfo) -> datetime:
        """The latest run at or before ``at`` on the clock of ``zone``, in UTC."""
        local, margin = _on_clock(at, zone)
        wall = self.previous_at_or_before(local + margin)
        found: datetime | None = None
        while True:
            for moment in self._instants(wall, zone):
                if moment <= at and (found is None or moment > found):
                    found = moment
            if found is not None and wall <= local - margin:
                return found
            wall = self.previous_at_or_before(wall - timedelta(minutes=1))

    def _instants(self, wall: datetime, zone: tzinfo) -> list[datetime]:
        """When the clock of ``zone`` shows ``wall`` and this schedule runs then."""
        first, second = (wall.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1))
        every_hour = len(self.hours) == 24
        if first == second:
            return [first]
        if first < second:  # The clock shows this time twice.
            return [first, second] if every_hour else [second]
        if every_hour:
            return []
        # The clock skips this time: the first minute after the gap.
        moment = second
        while moment.astimezone(zone).replace(tzinfo=None) < wall:
            moment += timedelta(minutes=1)
        return [moment]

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


def _on_clock(moment: datetime, zone: tzinfo) -> tuple[datetime, timedelta]:
    """What the clock of ``zone`` shows, and how far off it a search has to start."""
    before, after = (
        (moment + step).astimezone(zone).utcoffset() for step in (-_CLOCK_CHANGE, _CLOCK_CHANGE)
    )
    margin = timedelta(0) if before == after else _CLOCK_CHANGE
    return moment.astimezone(zone).replace(tzinfo=None), margin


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
    if any_weekday and min(parsed[2][0]) > max(_LONGEST_MONTH[month] for month in parsed[3][0]):
        raise CronError(f"{expression!r} never runs: no such month has that day")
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


_DAY_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
# More of them than this, and the five fields say it better.
_MOST_TIMES = 3


def in_words(expression: str) -> str | None:
    """When a schedule runs, such as "every day at 06:00". None when it takes too many words."""
    schedule = parse(expression)
    if len(schedule.months) != 12:
        return None
    minutes, hours = sorted(schedule.minutes), sorted(schedule.hours)
    any_weekday = schedule.any_weekday or len(schedule.weekdays) == 7
    if schedule.any_day and any_weekday:
        if often := _often(minutes, hours):
            return often
        days = "every day"
    elif schedule.any_day:
        days = _weekdays(schedule.weekdays)
    elif any_weekday and len(schedule.days) == 1:
        days = f"on day {min(schedule.days)} of every month"
    else:
        return None
    if len(minutes) != 1 or len(hours) > _MOST_TIMES:
        return None
    return f"{days} at {_listed([f'{hour:02}:{minutes[0]:02}' for hour in hours])}"


def _often(minutes: list[int], hours: list[int]) -> str | None:
    """What runs several times a day at even distances."""
    if len(hours) == 24:
        if minutes == [0]:
            return "every hour"
        if len(minutes) == 1:
            return f"every hour, {minutes[0]} min past"
        step = _even(minutes, 60)
        return None if step is None else "every minute" if step == 1 else f"every {step} minutes"
    step = _even(hours, 24)
    return f"every {step} hours" if step and minutes == [0] else None


def _even(values: list[int], within: int) -> int | None:
    """The distance between ``values`` when it is always the same, also over the end."""
    step = within // len(values)
    return step if len(values) > 1 and values == list(range(0, within, step)) else None


def _weekdays(days: frozenset[int]) -> str:
    if days == {1, 2, 3, 4, 5}:
        return "on weekdays"
    # A week starts on Monday here.
    return f"every {_listed([_DAY_NAMES[day] for day in sorted(days, key=lambda day: day or 7)])}"


def _listed(words: list[str]) -> str:
    return " and ".join(filter(None, (", ".join(words[:-1]), words[-1])))
