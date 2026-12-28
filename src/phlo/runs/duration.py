"""How long something took, the same words wherever phlo tells about a run."""

from __future__ import annotations


def duration(ms: float | None) -> str:
    """A duration people read at a glance: 240ms, 1.5s, 1m 49s."""
    if ms is None:
        return ""
    if round(ms) < 1000:
        return f"{ms:.0f}ms"
    seconds = ms / 1000.0
    if round(seconds, 1) < 60:
        return f"{seconds:.1f}s"
    minutes, rest = divmod(int(round(seconds)), 60)
    if minutes < 60:
        return f"{minutes}m {rest:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"
