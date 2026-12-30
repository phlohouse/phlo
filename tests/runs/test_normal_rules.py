"""How phlo learns what a service's output normally is, number by number."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from phlo.runs import normal
from phlo.runs.normal import Normal, Seen

if TYPE_CHECKING:
    from pathlib import Path

T0 = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def stamp(**later: float) -> str:
    return (T0 + timedelta(**later)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def test_the_usual_spacing_follows_new_sightings_slowly() -> None:
    seen = Seen(count=1)
    seen.space(10)
    assert (seen.every, seen.spread) == (10, 0)
    seen.count = 2
    seen.space(20)
    assert (seen.every, seen.spread) == (11, 1)
    seen.space(-1)  # A line from before says nothing about the spacing.
    assert (seen.every, seen.spread) == (11, 1)
    seen.space(10_000)  # One long silence counts as five usual ones.
    assert (seen.every, seen.spread) == pytest.approx((15.4, 5.3))


def test_lines_written_at_once_have_no_spacing_until_time_passes() -> None:
    seen = Seen(count=2)
    seen.space(30)
    assert (seen.every, seen.spread) == (3, 3)


def test_what_is_learned_from_lines_is_kept_whole(tmp_path: Path) -> None:
    known = Normal("trino")
    lines = [
        (stamp(), "INFO started 1"),
        ("no time", "INFO started 2"),
        (stamp(seconds=10), "WARN started 3"),
        (stamp(seconds=10), "INFO the same moment"),
        (stamp(seconds=11), "   "),
        (stamp(seconds=12), "\tat Main.java"),
        (stamp(minutes=10), "INFO started 4"),
        (stamp(minutes=11), "ERROR started 5"),
        (stamp(minutes=12), "ERROR started 6"),
    ]

    assert known.learn("one", lines) == 6
    assert known.learn("one", lines) == 0
    assert known.learn("two", [(stamp(seconds=-5), "INFO started 0")]) == 1

    assert known.to_dict() == {
        "service": "trino",
        "since": stamp(seconds=-5),
        "read_to": {
            "one": "2026-01-02T03:16:05+00:00",
            "two": "2026-01-02T03:04:00+00:00",
        },
        "lines": 7,
        "buckets": {"2026-01-02T03:00": 4, "2026-01-02T03:10": 3},
        "templates": {
            "INFO started N": {
                "n": 3,
                "first": stamp(),
                "last": stamp(minutes=10),
                "every": 600.0,
                "spread": 0.0,
                "level": None,
                "sample": "INFO started 1",
            },
            "WARN started N": {
                "n": 1,
                "first": stamp(seconds=10),
                "last": stamp(seconds=10),
                "every": 0.0,
                "spread": 0.0,
                "level": "warn",
                "sample": "WARN started 3",
            },
            "at Main.java": {
                "n": 1,
                "first": stamp(seconds=12),
                "last": stamp(seconds=12),
                "every": 0.0,
                "spread": 0.0,
                "level": None,
                "sample": "at Main.java",
                "part": True,
            },
            "ERROR started N": {
                "n": 2,
                "first": stamp(minutes=11),
                "last": stamp(minutes=12),
                "every": 60.0,
                "spread": 0.0,
                "level": "error",
                "sample": "ERROR started 5",
            },
        },
    }
    normal.save(tmp_path / "runs", known)
    assert normal.load(tmp_path / "runs", "trino") == known
    assert normal.known_services(tmp_path / "runs") == ["trino"]


def test_a_line_keeps_the_worst_level_it_had() -> None:
    known = Normal("api")
    said = [
        '{"level": "info", "msg": "full"}',
        '{"level": "warning", "msg": "full"}',
        '{"level": "error", "msg": "full"}',
        '{"level": "warning", "msg": "full"}',
    ]
    levels = []
    for second, line in enumerate(said):
        known.learn("one", [(stamp(seconds=second), line)])
        levels.append(known.templates["full"].level)
    assert levels == [None, "warn", "error", "error"]


def test_a_silence_across_a_restart_is_no_spacing() -> None:
    known = Normal("api")
    known.learn("one", [(stamp(), "tick"), (stamp(seconds=5), "tick")])
    known.learn("one", [(stamp(hours=1), "tick")], up_since=stamp(seconds=5))
    assert known.templates["tick"].every > 5  # It was up from that very moment on.
    known = Normal("api")
    known.learn("one", [(stamp(), "tick"), (stamp(seconds=5), "tick")])
    known.learn("one", [(stamp(hours=1), "tick")], up_since=stamp(seconds=6))
    assert known.templates["tick"].every == 5


def test_only_so_much_is_kept(monkeypatch) -> None:
    monkeypatch.setattr(normal, "_BUCKETS_KEPT", 2)
    monkeypatch.setattr(normal, "_TEMPLATES_KEPT", 2)
    known = Normal("api")
    known.learn("one", [(stamp(minutes=20 * n), f"line {word}") for n, word in enumerate("abc")])
    assert sorted(known.templates) == ["line b", "line c"]
    assert sorted(known.buckets) == ["2026-01-02T03:20", "2026-01-02T03:40"]


@pytest.mark.parametrize(
    ("text", "reduced"),
    [
        ("\x1b[31m2026-01-02 03:04:05,123 WARN x\x1b[0m", ("WARN x", "WARN x", "warn")),
        ("[03:04:05] took  1.5  s", ("took N s", "took  1.5  s", None)),
        ("id 12345678-1234-1234-1234-123456789abc", ("id ID", None, None)),
        ("job run-2026-abcdef9 is 0xdeadbeef", ("job ID is ID", None, None)),
        ("x" * 400, ("x" * 160, "x" * 300, None)),
        ('{"msg": "a", "level": "error"}', ("a", "a", "error")),
        ('{"error": "b", "level": 3}', ("b", "b", None)),
        ('{"level": "error"}', ('{"level": "error"}', '{"level": "error"}', "error")),
        ('{"msg": "WARN c", "level": "odd"}', ("WARN c", "WARN c", "warn")),
        ("{broken", ("{broken", "{broken", None)),
        ("Traceback (most recent call last):", (None, None, "error")),
        ("info: no ERROR seen", (None, None, "error")),
        ("level=info msg=ERROR", (None, None, None)),
        ("java.lang.OutOfMemoryError: heap", (None, None, "error")),
    ],
)
def test_a_line_is_reduced_to_what_it_says(text: str, reduced: tuple[Any, ...]) -> None:
    shape, readable, level = normal.reduce(text)
    assert (shape, level) == (reduced[0] or shape, reduced[2])
    assert readable == (reduced[1] or readable)


def _regular(**changes: Any) -> Seen:
    kept = {"count": 20, "first": stamp(hours=-1), "last": stamp(), "every": 60.0, "spread": 30.0}
    return Seen(**(kept | changes))


@pytest.mark.parametrize(
    ("changes", "after", "missed"),
    [
        ({}, 301, True),
        ({}, 300, False),
        ({"count": 19}, 301, False),
        ({"first": stamp(minutes=-59)}, 301, False),
        ({"first": "damaged"}, 301, False),
        ({"last": "damaged"}, 301, False),
        ({"spread": 30.1}, 301, False),
        ({"every": 0.0, "spread": 0.0}, 9_999, False),
        ({"every": 600.0}, 3_001, True),
        ({"every": 601.0}, 9_999, False),
        # A line that comes every second is not missed before two minutes.
        ({"every": 1.0, "spread": 0.1}, 120, False),
        ({"every": 1.0, "spread": 0.1}, 121, True),
    ],
)
def test_a_regular_line_is_missed_after_five_of_its_gaps(
    changes: dict[str, Any], after: float, missed: bool
) -> None:
    seen = _regular(**changes)
    known = Normal("api", templates={"tick": seen})
    found = known.missing(T0 + timedelta(seconds=after))
    assert found == ([(seen, seen.every, after)] if missed else [])


def test_the_longest_silence_comes_last_and_a_restart_gives_time() -> None:
    old, new = _regular(first=stamp(hours=-2), last=stamp(seconds=-50)), _regular()
    known = Normal("api", templates={"old": old, "new": new})
    now = T0 + timedelta(seconds=400)
    assert [line[0] for line in known.missing(now)] == [new, old]
    assert known.missing(now, up_since=stamp(seconds=100)) == []
    late = known.missing(now, up_since=stamp(seconds=99))
    assert [silent for _seen, _usual, silent in late] == [400, 450]  # Silent since it last spoke.


@pytest.mark.parametrize(
    ("hours", "now", "found"),
    [
        ([100] * 6, 301, (301, 100, 100)),
        ([100] * 6, 300, None),
        ([100] * 5, 999, None),
        ([10, 20, 30, 40, 50, 60], 260, (260, 10, 60)),
        ([10, 20, 30, 40, 50, 60], 259, None),
    ],
)
def test_noise_is_three_times_the_busiest_hour(hours: list[int], now: int, found: Any) -> None:
    start = T0.replace(minute=0, second=0)
    buckets = {normal._bucket(start - timedelta(hours=n + 1)): c for n, c in enumerate(hours)}
    buckets[normal._bucket(start)] = now
    known = Normal("api", buckets=buckets)
    assert known.noisy(start, start + timedelta(hours=1)) == found


def test_new_is_what_came_after_the_time_of_learning() -> None:
    def seen(level: str | None, **later: float) -> Seen:
        return Seen(first=stamp(**later), level=level)

    known = Normal(
        "api",
        since=stamp(),
        templates={
            "early": seen("error", minutes=59),
            "warned": seen("warn", hours=2),
            "ordinary": seen(None, hours=2),
            "failed": seen("error", hours=3),
            "settled": seen(None, hours=24),
        },
    )
    assert [shape for shape, _ in known.new(T0)] == ["failed", "warned", "settled"]
    assert [shape for shape, _ in known.new(T0 + timedelta(hours=3))] == ["failed", "settled"]
    assert known.learning(T0 + timedelta(minutes=59))
    assert not known.learning(T0 + timedelta(minutes=60))
    assert Normal("api").learning(T0)


@pytest.mark.parametrize(
    "written", ["[]", "{", '{"templates": [], "buckets": [], "read_to": [], "lines": null}']
)
def test_a_damaged_record_starts_again(tmp_path: Path, written: str) -> None:
    path = tmp_path / "normal" / "my_api.json"
    path.parent.mkdir()
    path.write_text(written)
    assert normal.load(tmp_path / "runs", "my/api") == Normal("my/api")
    assert normal.known_services(tmp_path / "runs") == []


def test_what_is_odd_in_a_record_is_left_out(tmp_path: Path) -> None:
    path = tmp_path / "normal" / "api.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"templates": {"a": {"level": 3}, "b": 1}, "buckets": {"x": "2"}}))
    assert normal.load(tmp_path / "runs", "api") == Normal(
        "api", buckets={"x": 2}, templates={"a": Seen()}
    )
