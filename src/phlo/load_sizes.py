"""How many rows each table usually gets in a load, and which loads are unusual.

phlo notes the size of every load that worked in ``.phlo/state/load-sizes`` and
compares it with the loads before it. Observatory marks a load that is far from
what is usual, and ``alerts:`` in ``phlo.yaml`` sends one (``load_unusual``).

What counts as usual:

* Nothing, until there are two weeks of loads. A quiet Sunday is not a surprise
  to someone who has seen two of them.
* Then the range of the loads before, without the smallest and the largest one.
  Where there are enough loads of the same weekday and hour, or of the same hour,
  only those count. An hour earlier or later is the same, for one that ran late.
* Unusual loads do not count, so an outage does not become normal. What happened
  three times in three months does: that is how this table is. Several in a row
  are one time.
* Five unusual loads in a row, over four days or more, are a new normal. phlo
  forgets what came before and learns again.

A load of one day's partition belongs to that day, whenever it ran, so loading
old days teaches phlo at once what is usual.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote, unquote

from phlo.capabilities.alerts import AlertEvent
from phlo.capabilities.refs import is_owned_ref, is_try_ref
from phlo.capabilities.runtime import RuntimeContext, routing_from_context
from phlo.config.env import resolve_project_root
from phlo.logging import get_logger
from phlo.process_lock import hold_lock

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Generator, Mapping, Sequence
    from zoneinfo import ZoneInfo

logger = get_logger(__name__)

RECORDS = Path(".phlo") / "state" / "load-sizes"

# How long phlo watches a table before it says anything, and from how many loads.
_LEARNS_FOR = timedelta(days=14)
_ENOUGH = 5
# What is usual may change with the seasons, so older loads do not count. It holds
# the last three month ends. A table that loads once a month needs some more.
_COUNTS_FOR = timedelta(days=100)
_AT_LEAST_LAST = 12
# A load every hour for three months.
_KEPT = 2_200
# How far outside the usual range a load must be.
_TOLERANCE = 0.5
# Few rows vary by chance: a source of 4 a day has 8 on some. So this many standard
# deviations do not count either.
_CHANCE = 3
_NO_SURPRISE = 3
_NEW_NORMAL_LOADS = 5
_NEW_NORMAL_AFTER = timedelta(days=4)
_RECENT = timedelta(days=2)
_LOCK_SECONDS = 5.0
# Alerts look this far back, so that a load noted while they looked is not missed.
_OVERLAP = timedelta(minutes=10)
_NEWS = timedelta(days=1)

Side = Literal["low", "high"]


@dataclass(frozen=True, slots=True)
class LoadSize:
    """The size of one load, and how it compared with the loads before it."""

    run_id: str
    # When it was loaded.
    at: datetime
    # The moment it belongs to: the start of its partition, else when it was loaded.
    of: datetime
    rows: int
    # The load said nothing, so these are all the rows the table had after it.
    counted: bool = False
    partition: str | None = None
    # Loads of different kinds are not compared, such as those of two countries.
    series: str = ""
    # The usual range. None while phlo is still learning it.
    low: int | None = None
    high: int | None = None
    # On which side of the range it is far out.
    odd: Side | None = None
    # The same, for a load like some before it that were far out too. That is no surprise.
    known: Side | None = None
    # Whether this is the one of its kind in a row to tell about.
    tell: bool = False

    @property
    def side(self) -> Side | None:
        """On which side of most other loads it is far out, a surprise or not."""
        return self.odd or self.known


@dataclass(slots=True)
class _Record:
    """The loads of one asset, oldest first by the moment they belong to."""

    loads: list[LoadSize] = field(default_factory=list)
    # Since when each series has been learned.
    since: dict[str, datetime] = field(default_factory=dict)


# -- judging -------------------------------------------------------------------


def _far_out(rows: int, low: int, high: int) -> Side | None:
    chance_low, chance_high = (_CHANCE * math.sqrt(max(edge, 1)) for edge in (low, high))
    if rows < min(low * (1 - _TOLERANCE), low - chance_low):
        return "low"
    if rows > max(high * (1 + _TOLERANCE), high + chance_high):
        return "high"
    return None


def _streaks(loads: Sequence[LoadSize]) -> list[list[LoadSize]]:
    """The loads in order, with those that are strange in the same way in a row put together."""
    found: list[list[LoadSize]] = []
    for load in loads:
        if load.side is not None and found and found[-1][-1].side == load.side:
            found[-1].append(load)
        else:
            found.append([load])
    return found


def _is_new_normal(streak: Sequence[LoadSize]) -> bool:
    return len(streak) >= _NEW_NORMAL_LOADS and streak[-1].of - streak[0].of >= _NEW_NORMAL_AFTER


def _comparable(load: LoadSize, before: Sequence[LoadSize], zone: ZoneInfo) -> list[int]:
    """The rows of the loads most like this one: same weekday and hour, same hour, or all."""
    here = load.of.astimezone(zone)

    def same_hour(other: datetime) -> bool:
        return (other.hour - here.hour + 1) % 24 <= 2

    moments = [(each.of.astimezone(zone), each.rows) for each in before]
    hour = [(of, rows) for of, rows in moments if same_hour(of)]
    day = [(of, rows) for of, rows in hour if of.weekday() == here.weekday()]
    alike = next((group for group in (day, hour) if len(group) >= _ENOUGH), moments)
    return [rows for _, rows in alike]


def judge(
    load: LoadSize, earlier: Sequence[LoadSize], since: datetime, zone: ZoneInfo
) -> tuple[LoadSize, datetime]:
    """``load`` with what was usual before it, and since when its series is learned."""
    before = [each for each in earlier if each.of < load.of]
    counting: list[LoadSize] = []
    strange: list[LoadSize] = []
    for streak in _streaks(before):
        if _is_new_normal(streak):
            since, counting = max(since, streak[0].of), list(streak)
        else:
            (counting if streak[0].side is None else strange).append(streak[0])
    counts_from = max(since, load.of - _COUNTS_FOR)
    recent = [each for each in counting if each.of >= since]
    recent = [
        each
        for index, each in enumerate(recent)
        if each.of >= counts_from or index >= len(recent) - _AT_LEAST_LAST
    ]
    if len(recent) < _ENOUGH or load.of - since < _LEARNS_FOR:
        return load, since
    usual = sorted(_comparable(load, recent, zone))[1:-1]
    low, high = usual[0], usual[-1]
    side = _far_out(load.rows, low, high)
    if side is not None:
        alike = [each.rows for each in strange if each.side == side and each.of >= counts_from]
        # From the farthest out, so this many were at least that far.
        alike.sort(reverse=side == "high")
        if len(alike) >= _NO_SURPRISE:
            edge = alike[_NO_SURPRISE - 1]
            low, high = min(low, edge), max(high, edge)
            if _far_out(load.rows, low, high) is None:
                return replace(load, low=low, high=high, known=side), since
    # Reloading last year should not tell about last year's holidays.
    recently = load.at - load.of <= 2 * (load.of - before[-1].of) + _RECENT
    # Only the first in a row that is news is told: those before it may have been old.
    row = _streaks(before)[-1]
    told = row[-1].odd == side and any(each.tell for each in row)
    tell = side is not None and recently and not told
    return replace(load, low=low, high=high, odd=side, tell=tell), since


# -- keeping -------------------------------------------------------------------


def _folder(root: Path, environment: str) -> Path:
    # A ref can hold a slash.
    return root / RECORDS / quote(environment, safe="")


def _path(root: Path, environment: str, asset_key: str) -> Path:
    return _folder(root, environment) / f"{quote(asset_key, safe='')}.json"


def _load(value: Mapping[str, Any]) -> LoadSize:
    rest = {name: each for name, each in value.items() if name not in ("at", "of")}
    at, of = (datetime.fromisoformat(value[name]) for name in ("at", "of"))
    return LoadSize(at=at, of=of, **rest)


def _record(path: Path, wanted: Callable[[dict[str, Any]], bool] = lambda _: True) -> _Record:
    """What is kept of an asset. A table that loads every hour has thousands of loads,
    so ``wanted`` picks those that are needed."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        return _Record(
            loads=[_load(each) for each in document["loads"] if wanted(each)],
            since={
                series: datetime.fromisoformat(moment)
                for series, moment in document["since"].items()
            },
        )
    except FileNotFoundError:
        pass
    except (ValueError, KeyError, TypeError, AttributeError):
        # It only says what is usual, and that can be learned again.
        logger.warning("load_sizes_unreadable", path=str(path), exc_info=True)
    return _Record()


def _write(path: Path, record: _Record) -> None:
    document = {
        "since": record.since,
        "loads": [
            {
                name: value
                for name, value in asdict(load).items()
                if value is not None and value is not False and value != ""
            }
            for load in record.loads
        ],
    }
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(document, default=datetime.isoformat) + "\n", encoding="utf-8")
    temporary.replace(path)


@contextlib.contextmanager
def _alone(folder: Path) -> Generator[None]:
    """Hold the folder's lock: partitions of one table can load at the same time."""
    folder.mkdir(parents=True, exist_ok=True)
    until = time.monotonic() + _LOCK_SECONDS
    while True:
        with hold_lock(folder / ".lock") as held:
            if held:
                yield
                return
        if time.monotonic() > until:
            raise TimeoutError(f"{folder} is locked by another load")
        time.sleep(0.02)


def note(root: Path, environment: str, asset_key: str, load: LoadSize, zone: ZoneInfo) -> LoadSize:
    """Compare ``load`` with the loads before it, and keep it for those after it."""
    path = _path(root, environment, asset_key)
    with _alone(path.parent):
        record = _record(path)
        # A partition that loads again, or a run that reports twice, counts once.
        same = [each for each in record.loads if _is_again(each, load)]
        kept = [each for each in record.loads if each not in same]
        series = [each for each in kept if each.series == load.series]
        since = min(record.since.get(load.series, load.of), load.of)
        judged, learned_since = judge(load, series, since, zone)
        if any(each.odd == judged.odd for each in same):
            judged = replace(judged, tell=False)
        record.since[load.series] = learned_since
        kept.append(judged)
        record.loads = sorted(kept, key=lambda each: each.of)[-_KEPT:]
        _write(path, record)
    return judged


def _is_again(one: LoadSize, other: LoadSize) -> bool:
    if one.series != other.series:
        return False
    if one.partition is not None and not one.counted:
        return one.partition == other.partition and one.of == other.of
    return one.run_id == other.run_id


def sizes(
    root: Path, environment: str, asset_key: str, run_ids: Collection[str]
) -> dict[str, LoadSize]:
    """How large the load of an asset was in each of these runs.

    A run can load several partitions. An unusual one speaks for all of them.
    """
    found: dict[str, LoadSize] = {}
    path = _path(root, environment, asset_key)
    for load in _record(path, lambda each: each["run_id"] in run_ids).loads:
        if load.run_id not in found or found[load.run_id].odd is None:
            found[load.run_id] = load
    return found


# -- during a run --------------------------------------------------------------


_DATES = ("%Y-%m-%d", "%Y-%m-%d-%H:%M", "%Y-%m")


def _date(text: str, zone: ZoneInfo) -> datetime | None:
    for form in _DATES:
        with contextlib.suppress(ValueError):
            return datetime.strptime(text, form).replace(tzinfo=zone)
    return None


def _partition(key: str | None, zone: ZoneInfo) -> tuple[datetime | None, str]:
    """The moment a partition starts, and the rest of its key: ``uk`` of ``2026-12-24|uk``."""
    parts = key.split("|") if key else []
    moments = [_date(part, zone) for part in parts]
    rest = [part for part, moment in zip(parts, moments, strict=True) if moment is None]
    return next((moment for moment in moments if moment is not None), None), "|".join(rest)


def note_load(runtime: RuntimeContext, asset_key: str, rows: int | None) -> None:
    """Note the size of a load that worked. Never fails the load.

    Some tools do not say how many rows they wrote, such as phlo-transform. When
    alerts ask for unusual loads, the rows of the table are counted instead.
    """
    try:
        _note_load(runtime, asset_key, rows)
    except Exception:  # noqa: BLE001  # reason: what is usual must never fail a load
        logger.warning("load_size_not_noted", asset_key=asset_key, exc_info=True)


def _note_load(runtime: RuntimeContext, asset_key: str, rows: int | None) -> None:
    from phlo.config.project import project_timezone

    root = resolve_project_root(None)
    routing = routing_from_context(runtime)
    ref = routing.ref
    # A try is thrown away. A directory without .phlo is no project.
    run_id = runtime.run_id
    if run_id is None or is_try_ref(ref) or not (root / ".phlo").is_dir():
        return
    counted = rows is None
    if rows is None:
        rows = _rows_counted(runtime, asset_key, root)
    if rows is None:
        return
    zone, now = project_timezone(), datetime.now(UTC)
    starts, rest = _partition(runtime.partition_key, zone)
    load = LoadSize(
        run_id=run_id,
        at=now,
        # All the rows of a table say nothing about one partition.
        of=now if counted or starts is None else starts,
        rows=rows,
        counted=counted,
        partition=runtime.partition_key,
        series="all rows" if counted else rest,
    )
    # A staged load is one of the environment it is published to.
    environment = ref if ref and not is_owned_ref(ref) else _published_to(routing.environment)
    judged = note(root, environment, asset_key, load, zone)
    if judged.odd is not None:
        logger.warning(
            f"Unusual load: {asset_key}. {_words(judged)}",
            asset_key=asset_key,
            rows=judged.rows,
            usual_low=judged.low,
            usual_high=judged.high,
        )


def _published_to(environment: str | None) -> str:
    """The ref of the environment a run is for, which is the default when it names none."""
    from phlo.config.project import get_default_environment_ref, get_environment_targets

    default, ref = get_default_environment_ref()
    if environment is None or environment == default:
        return ref
    return get_environment_targets()[environment].nessie_ref


def _rows_counted(runtime: RuntimeContext, asset_key: str, root: Path) -> int | None:
    """All rows of the table an asset writes, when an alert needs them."""
    from phlo.capabilities.registry import get_capability_registry
    from phlo.config.project import load_project_model
    from phlo.row_counts import rows_after_load

    setting = load_project_model(root).alerts
    if (
        setting is None
        or "load_unusual" not in setting.events
        or is_ignored(asset_key, setting.ignore_unusual_loads)
    ):
        return None
    spec = next(
        (each for each in get_capability_registry().list("asset") if each.key == asset_key), None
    )
    table = spec.metadata.get("phlo/relation") if spec is not None else None
    return rows_after_load(runtime, table) if isinstance(table, str) and table else None


# -- telling -------------------------------------------------------------------


def is_ignored(asset_key: str, patterns: Sequence[str]) -> bool:
    """Whether ``alerts.ignore_unusual_loads`` names this asset, with ``*`` for any text."""
    return any(fnmatchcase(asset_key, pattern) for pattern in patterns)


def _words(load: LoadSize) -> str:
    low, high = load.low or 0, load.high or 0
    usual = f"{low:,}" if low == high else f"{low:,} to {high:,}"
    of = f" for {load.partition}" if load.partition and not load.counted else ""
    rows = f"{load.rows:,} row" + ("" if load.rows == 1 else "s")
    if load.counted:
        return f"It has {rows} after this load. It usually has {usual}."
    return f"It loaded {rows}{of}. It usually loads {usual}."


def _event(asset_key: str, load: LoadSize) -> AlertEvent:
    from phlo.runs.journal import short_run_id

    return AlertEvent(
        kind="load_unusual",
        key=f"load:{asset_key}:{load.run_id}:{load.partition or ''}",
        title=f"Unusual load: {asset_key}",
        message=(
            f"{_words(load)}\n"
            f"Run id: {load.run_id}. See it with: phlo logs --run {short_run_id(load.run_id)}"
        ),
        severity="warning",
        subject=asset_key,
        run_id=load.run_id,
        occurred_at=load.at,
        details={
            "rows": load.rows,
            "usual_low": load.low,
            "usual_high": load.high,
            "partition": load.partition,
        },
    )


def load_size_events(
    root: Path, state: Mapping[str, Any], ignored: Sequence[str] = ()
) -> tuple[list[AlertEvent], dict[str, Any]]:
    """One event for each unusual load since the last look, but not for more of the same."""
    now = datetime.now(UTC)
    if "at" not in state:
        # Someone who turns alerts on wants news, not history.
        return [], {"at": now.isoformat(), "said": []}
    # After alerts were off for long, only what is recent is news.
    after = max(datetime.fromisoformat(state["at"]) - _OVERLAP, now - _NEWS)
    said = set(state.get("said") or [])
    first = datetime.fromisoformat(state.get("first") or state["at"])
    events: dict[str, tuple[datetime, AlertEvent]] = {}
    for path in sorted((root / RECORDS).glob("*/*.json")):
        asset_key = unquote(path.stem)
        if path.stat().st_mtime < after.timestamp() or is_ignored(asset_key, ignored):
            continue
        for load in _record(path, lambda each: each.get("tell", False)).loads:
            if load.at >= max(after, first):
                event = _event(asset_key, load)
                events[f"{path.parent.name}:{event.key}"] = (load.at, event)
    new = [event for key, (_, event) in events.items() if key not in said]
    return new, {"at": now.isoformat(), "first": first.isoformat(), "said": sorted(events)}


__all__ = [
    "LoadSize",
    "is_ignored",
    "judge",
    "load_size_events",
    "note",
    "note_load",
    "sizes",
]
