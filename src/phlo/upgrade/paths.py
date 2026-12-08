"""Which releases a release upgrades from directly: the skip-release policy.

A release is tested upgrading from each of the two release lines before it
(N-1 and N-2), so ``phlo upgrade`` goes straight to it from either. An older
project steps through: it upgrades to a release that is at most two lines ahead
first. A release line is ``MAJOR.MINOR``; patch releases share their line.

``phlo upgrade`` always runs as the target release, so the target's own copy
of this module decides. Crossing a major version follows
``PREVIOUS_MAJOR_FINAL_LINES``: the release lines of the previous major that the
new major's first releases are tested from. A major without an entry blocks,
because nothing says which releases it was tested from (fail closed).
"""

from __future__ import annotations

from packaging.version import Version

__all__ = ["PREVIOUS_MAJOR_FINAL_LINES", "SUPPORTED_SKIP", "untested_upgrade_path"]

SUPPORTED_SKIP = 2
"""How many release lines one upgrade may move: N-2 to N is tested, N-3 is not."""

PREVIOUS_MAJOR_FINAL_LINES: dict[int, tuple[tuple[int, int], ...]] = {}
"""For each major version, the last release lines of the major before it, oldest first.

Add the entry in the release that starts the major, for example
``{1: ((0, 20), (0, 21))}`` when 1.0.0 follows 0.21.x.
"""


def _line(version: str) -> tuple[int, int]:
    parsed = Version(version)
    return parsed.major, parsed.minor


def _ordered_lines(current: tuple[int, int], target: tuple[int, int]) -> list[tuple[int, int]]:
    """Return the release lines from ``current`` to ``target`` as the policy counts them."""
    if current[0] == target[0]:
        return [(current[0], minor) for minor in range(current[1], target[1] + 1)]
    previous = list(PREVIOUS_MAJOR_FINAL_LINES.get(target[0], ()))
    if target[0] != current[0] + 1 or current not in previous:
        return []
    return previous[previous.index(current) :] + [
        (target[0], minor) for minor in range(target[1] + 1)
    ]


def untested_upgrade_path(current: str, target: str) -> str | None:
    """Return why upgrading ``current`` straight to ``target`` is untested, or None."""
    from_line, to_line = _line(current), _line(target)
    lines = _ordered_lines(from_line, to_line)
    if lines and len(lines) - 1 <= SUPPORTED_SKIP:
        return None
    if lines:
        step = lines[SUPPORTED_SKIP]
        return (
            f"phlo {target} is {len(lines) - 1} releases ahead of {current}, and a release "
            f"is only tested upgrading from the {SUPPORTED_SKIP} release lines before it. "
            f"Upgrade to {step[0]}.{step[1]} first (`phlo upgrade plan --to '{step[0]}.{step[1]}.*'`), "
            "then plan again, or pass --allow-untested-path to go straight there."
        )
    if to_line[0] > from_line[0] and to_line[0] in PREVIOUS_MAJOR_FINAL_LINES:
        oldest = PREVIOUS_MAJOR_FINAL_LINES[to_line[0]][0]
        return (
            f"phlo {target} is tested upgrading from {oldest[0]}.{oldest[1]} and later. "
            f"Upgrade to {oldest[0]}.{oldest[1]} first, or pass --allow-untested-path."
        )
    return (
        f"no tested upgrade path from phlo {current} to {target} is recorded. "
        "Upgrade one release line at a time, or pass --allow-untested-path."
    )
