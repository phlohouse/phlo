"""Small text pieces the monitor draws with: sparklines, bars, sizes and ages."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

_BLOCKS = " ▁▂▃▄▅▆▇█"


def sparkline(values: Sequence[float], width: int, *, ceiling: float | None = None) -> str:
    """The last ``width`` values as block characters, scaled to ``ceiling`` or the peak."""
    shown = list(values)[-width:]
    if not shown:
        return " " * width
    top = ceiling if ceiling else max(shown)
    if top <= 0:
        return ("▁" * len(shown)).rjust(width)
    marks = []
    for value in shown:
        level = max(0.0, min(1.0, value / top))
        index = round(level * (len(_BLOCKS) - 1))
        marks.append(_BLOCKS[max(1, index)] if value > 0 else "▁")
    return "".join(marks).rjust(width)


def bar(fraction: float, width: int) -> str:
    """A filled bar for a share between 0 and 1, padded with dots."""
    fraction = max(0.0, min(1.0, fraction))
    full = fraction * width
    whole = int(full)
    partial = " ▏▎▍▌▋▊▉"[int((full - whole) * 8)] if whole < width else ""
    text = "█" * whole + (partial.strip() or "")
    return text + "·" * (width - len(text))


def size(value: float | None) -> str:
    """Bytes in the binary units ``docker stats`` uses."""
    if value is None:
        return "-"
    amount = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(amount) < 1024 or unit == "TiB":
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TiB"


def rate(value: float | None) -> str:
    """Bytes a second."""
    return "-" if value is None else f"{size(value)}/s"


def parse_time(value: object) -> datetime | None:
    """An ISO timestamp as an aware datetime, or None."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if not isinstance(value, str) or not value or value.startswith("0001-"):
        return None
    text = value.replace("Z", "+00:00")
    # Runtimes print nanoseconds; Python reads at most microseconds.
    head, dot, tail = text.partition(".")
    if dot:
        digits = "".join(ch for ch in tail if ch.isdigit())
        zone = tail[len(digits) :]
        text = f"{head}.{digits[:6]}{zone}"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def span(seconds: float | None) -> str:
    """A length of time at a glance: 45s, 12m, 3h 05m, 2d."""
    if seconds is None:
        return "-"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours}h {minutes:02d}m"
    return f"{hours // 24}d"


def ago(moment: object, now: datetime | None = None) -> str:
    """How long ago ``moment`` was, or a dash when it is not known."""
    parsed = parse_time(moment)
    if parsed is None:
        return "-"
    now = now or datetime.now(UTC)
    return span((now - parsed).total_seconds()) + " ago"


# Braille dots, bottom to top, for the left and right column of one cell.
_LEFT_DOTS = (0x40, 0x04, 0x02, 0x01)
_RIGHT_DOTS = (0x80, 0x20, 0x10, 0x08)


def dots(values: Sequence[float], width: int, *, ceiling: float | None = None) -> str:
    """The last ``2 * width`` values as a dotted line, one braille dot per value.

    Each cell holds two values at four heights, so a quiet series reads as a
    dotted baseline and a busy one rises. Cells before the first value are
    blank.
    """
    shown = list(values)[-2 * width :]
    if not shown:
        return " " * width
    top = ceiling if ceiling else max(shown)
    levels = [
        0 if top <= 0 else max(0, min(3, round(max(0.0, value) / top * 3))) for value in shown
    ]
    if len(levels) % 2:
        levels.insert(0, -1)
    cells = []
    for index in range(0, len(levels), 2):
        code = 0x2800
        left, right = levels[index], levels[index + 1]
        if left >= 0:
            code |= _LEFT_DOTS[left]
        code |= _RIGHT_DOTS[right]
        cells.append(chr(code))
    return "".join(cells).rjust(width)


def thin_bar(fraction: float, width: int) -> tuple[str, str]:
    """A thin bar for a share between 0 and 1: the filled part and the track after it."""
    fraction = max(0.0, min(1.0, fraction))
    filled = round(fraction * width)
    if fraction > 0 and filled == 0:
        filled = 1
    return "━" * filled, "─" * (width - filled)


def column_chart(
    values: Sequence[float], width: int, height: int, *, ceiling: float | None = None
) -> list[str]:
    """The last ``width`` values as columns ``height`` rows tall, newest on the right."""
    shown = list(values)[-width:]
    top = ceiling if ceiling else max(shown, default=0.0)
    eighths = [
        0 if top <= 0 else round(max(0.0, min(1.0, value / top)) * height * 8) for value in shown
    ]
    rows = []
    for row in range(height - 1, -1, -1):
        line = []
        for amount in eighths:
            part = amount - row * 8
            line.append("█" if part >= 8 else _BLOCKS[part] if part > 0 else " ")
        rows.append("".join(line).rjust(width))
    return rows


def compact(value: float | None, *, per_second: bool = False) -> str:
    """Bytes in few characters, as tight columns want them: 512B, 44.9K, 731M, 2.0G."""
    if value is None:
        return "·"
    amount = float(value)
    for unit in ("B", "K", "M", "G", "T"):
        if abs(amount) < 1024 or unit == "T":
            text = (
                f"{amount:.0f}{unit}" if unit in {"B"} or amount >= 100 else f"{amount:.1f}{unit}"
            )
            return text + ("/s" if per_second else "")
        amount /= 1024
    return f"{amount:.1f}T"
