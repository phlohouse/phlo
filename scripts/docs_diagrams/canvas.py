"""A small SVG canvas for the documentation's diagrams.

Pages are read on phones, in light and dark themes, and on GitHub. So every
diagram is one narrow column, carries its own dark card, and uses no text below
12 units. Drawing fails when text does not fit its shape, because nobody notices
an overflowing label in a diff.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from html import escape

WIDTH = 440
PADDING = 20
FONT = "Geist, Inter, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
MONO = "'Geist Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

INK = "#eceef1"
MUTED = "#aeb2ba"
LINE = "#4a5160"

# tone: (fill, outline, text)
TONES: dict[str, tuple[str, str, str]] = {
    "plain": ("#1b1f26", "#3a404c", INK),
    "ghost": ("none", "#4a5160", MUTED),
    "blue": ("#16283d", "#5b93d6", "#a9cdf8"),
    "green": ("#13291f", "#4fa97b", "#93dcb3"),
    "amber": ("#2f2411", "#c08f3e", "#f3c983"),
    "red": ("#331b1b", "#c9625a", "#f7aaa3"),
    "violet": ("#241e39", "#8a74cf", "#c9bbf7"),
}

_NARROW = set("iljtfrI.,:;'|!()[]/ -")
_WIDE = set("mwMW@%")


def text_width(text: str, size: float, *, bold: bool = False, mono: bool = False) -> float:
    """Estimate the width of a label, slightly on the wide side."""
    if mono:
        return len(text) * size * 0.61
    units = sum(
        0.33 if c in _NARROW else 0.88 if c in _WIDE else 0.67 if c.isupper() else 0.57
        for c in text
    )
    return units * size * (1.05 if bold else 1.0)


class Diagram:
    """Collects shapes and renders them on a dark card that fits their height."""

    def __init__(self, title: str) -> None:
        """Start a diagram. ``title`` is what a screen reader says about the file."""
        self.title = title
        self._shapes: list[str] = []
        self._bottom = 0.0

    def _reach(self, x: float, y: float) -> None:
        if not 0 <= x <= WIDTH:
            raise ValueError(f"{self.title}: a shape reaches x={x:.0f}, outside 0..{WIDTH}")
        self._bottom = max(self._bottom, y)

    def _fits(self, label: str, width: float, available: float) -> None:
        if width > available:
            raise ValueError(
                f"{self.title}: {label!r} needs {width:.0f} units, has {available:.0f}"
            )

    def text(
        self,
        x: float,
        y: float,
        label: str,
        *,
        size: float = 14,
        color: str = MUTED,
        bold: bool = False,
        mono: bool = False,
        anchor: str = "start",
    ) -> None:
        """Write one line of text with its baseline at ``y``."""
        width = text_width(label, size, bold=bold, mono=mono)
        left = {"start": x, "middle": x - width / 2, "end": x - width}[anchor]
        self._fits(label, width, WIDTH - 8 if left >= 4 else 0)
        self._reach(left + width, y + size * 0.3)
        weight = ' font-weight="600"' if bold else ""
        family = f' font-family="{MONO}"' if mono else ""
        self._shapes.append(
            f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" fill="{color}"'
            f' text-anchor="{anchor}"{weight}{family}>{escape(label)}</text>'
        )

    def heading(self, y: float, label: str, *, x: float = PADDING, tone: str = "plain") -> None:
        """Name a part of the diagram."""
        color = INK if tone == "plain" else TONES[tone][2]
        self.text(x, y, label, size=15, color=color, bold=True)

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        tone: str = "plain",
        dashed: bool = False,
        filled: bool = True,
        radius: float = 8,
    ) -> None:
        """Draw a rounded rectangle, or only its outline."""
        self._reach(x, y)
        self._reach(x + w, y + h)
        fill, outline, _ = TONES[tone] if filled else ("none", *TONES[tone][1:])
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        self._shapes.append(
            f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{radius:g}"'
            f' fill="{fill}" stroke="{outline}" stroke-width="1.5"{dash}/>'
        )

    def box(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        label: str,
        *notes: str,
        tone: str = "plain",
        mono: bool = False,
        dashed: bool = False,
        size: float = 15,
        align: str = "middle",
    ) -> None:
        """Draw a rectangle with a label and smaller notes under it, centred vertically."""
        self.rect(x, y, w, h, tone=tone, dashed=dashed)
        self._fits(label, text_width(label, size, bold=not mono, mono=mono), w - 10)
        for note in notes:
            self._fits(note, text_width(note, 13), w - 10)
        line = 17
        block = size + line * len(notes)
        self._fits(label, block, h - 4)
        at = x + w / 2 if align == "middle" else x + 14
        top = y + (h - block) / 2 + size * 0.84
        self.text(
            at, top, label, size=size, color=TONES[tone][2], bold=not mono, mono=mono, anchor=align
        )
        for number, note in enumerate(notes, 1):
            self.text(at, top + number * line + 1, note, size=13, anchor=align)

    def pill(self, x: float, y: float, label: str, *, tone: str = "plain") -> float:
        """Draw a small rounded label from the left edge ``x`` and return its width."""
        width = text_width(label, 13, bold=True) + 18
        self.rect(x, y, width, 24, tone=tone, radius=12)
        self.text(
            x + width / 2,
            y + 16.5,
            label,
            size=13,
            color=TONES[tone][2],
            bold=True,
            anchor="middle",
        )
        return width

    def path(
        self,
        *points: tuple[float, float],
        tone: str | None = None,
        dashed: bool = False,
        head: bool = True,
        width: float = 2,
    ) -> None:
        """Draw a line through the points, with an arrow head at the end."""
        color = TONES[tone][1] if tone else MUTED
        for x, y in points:
            self._reach(x, y)
        course = " ".join(f"{'M' if i == 0 else 'L'}{x:g} {y:g}" for i, (x, y) in enumerate(points))
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        self._shapes.append(
            f'<path d="{course}" fill="none" stroke="{color}" stroke-width="{width:g}"'
            f' stroke-linejoin="round"{dash}/>'
        )
        if head:
            (x0, y0), (x1, y1) = points[-2:]
            length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            ux, uy = (x1 - x0) / length, (y1 - y0) / length
            corners = [
                (x1 + ux * 2, y1 + uy * 2),
                (x1 - ux * 8 - uy * 5.5, y1 - uy * 8 + ux * 5.5),
                (x1 - ux * 8 + uy * 5.5, y1 - uy * 8 - ux * 5.5),
            ]
            shape = " ".join(f"{x:.1f},{y:.1f}" for x, y in corners)
            self._shapes.append(f'<polygon points="{shape}" fill="{color}"/>')

    def dot(self, x: float, y: float, *, tone: str = "blue", radius: float = 6) -> None:
        """Draw a dot, for events on a timeline."""
        self._reach(x + radius, y + radius)
        self._shapes.append(
            f'<circle cx="{x:g}" cy="{y:g}" r="{radius:g}" fill="{TONES[tone][1]}"/>'
        )

    def store(
        self, x: float, y: float, w: float, h: float, label: str, *notes: str, tone: str = "plain"
    ) -> None:
        """Draw a database: a cylinder with a label."""
        self._reach(x, y)
        self._reach(x + w, y + h)
        fill, outline, color = TONES[tone]
        rx, ry = w / 2, 8
        self._shapes.append(
            f'<path d="M{x:g} {y + ry:g} a{rx:g} {ry} 0 0 1 {w:g} 0 v{h - 2 * ry:g}'
            f' a{rx:g} {ry} 0 0 1 {-w:g} 0 z" fill="{fill}" stroke="{outline}" stroke-width="1.5"/>'
            f'<path d="M{x:g} {y + ry:g} a{rx:g} {ry} 0 0 0 {w:g} 0" fill="none"'
            f' stroke="{outline}" stroke-width="1.5"/>'
        )
        for item in (label, *notes):
            self._fits(
                item, text_width(item, 14 if item == label else 13, bold=item == label), w - 8
            )
        middle = y + ry + h / 2 + 5 - 8.5 * len(notes)
        self.text(x + w / 2, middle, label, size=14, color=color, bold=True, anchor="middle")
        for number, note in enumerate(notes, 1):
            self.text(x + w / 2, middle + 17 * number, note, size=13, anchor="middle")

    def table(
        self,
        x: float,
        y: float,
        columns: Sequence[tuple[str, float]],
        rows: Sequence[Sequence[str]],
        *,
        name: str = "",
        rows_tone: Mapping[int, str] | None = None,
        cells_tone: Mapping[tuple[int, int], str] | None = None,
        row_height: float = 26,
    ) -> float:
        """Draw a small table of values and return the y of its lower edge."""
        rows_tone, cells_tone = rows_tone or {}, cells_tone or {}
        width = sum(w for _, w in columns)
        if name:
            self.text(x, y + 12, name, size=14, color=INK, mono=True)
            y += 22
        self.rect(x, y, width, row_height * (len(rows) + 1), radius=6)
        for number, tone in rows_tone.items():
            self._cell(x, y + row_height * (number + 1), width, row_height, tone)
        for (number, column), tone in cells_tone.items():
            left = x + sum(w for _, w in columns[:column])
            self._cell(left, y + row_height * (number + 1), columns[column][1], row_height, tone)
        for number, row in enumerate([[name for name, _ in columns], *rows]):
            base = y + row_height * number + row_height * 0.67
            left = x
            for column, value in enumerate(row):
                tone = cells_tone.get((number - 1, column), rows_tone.get(number - 1, "plain"))
                available = columns[column][1]
                self._fits(value, text_width(value, 13), available - 8)
                self.text(
                    left + 9,
                    base,
                    value,
                    size=13,
                    color=MUTED if number == 0 else TONES[tone][2],
                )
                left += available
            if number:
                self._rule(x, y + row_height * number, width)
        return y + row_height * (len(rows) + 1)

    def _cell(self, x: float, y: float, w: float, h: float, tone: str) -> None:
        self._shapes.append(
            f'<rect x="{x + 1:g}" y="{y + 1:g}" width="{w - 2:g}" height="{h - 2:g}" rx="3"'
            f' fill="{TONES[tone][0]}"/>'
        )

    def _rule(self, x: float, y: float, w: float) -> None:
        self._shapes.append(
            f'<path d="M{x:g} {y:g} h{w:g}" stroke="{TONES["plain"][1]}" stroke-width="1"/>'
        )

    def render(self) -> str:
        """Return the finished SVG."""
        height = self._bottom + PADDING
        body = "\n".join(self._shapes)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="560" height="{height * 560 / WIDTH:.0f}"'
            f' viewBox="0 0 {WIDTH} {height:g}" role="img" font-family="{FONT}">\n'
            f"<title>{escape(self.title)}</title>\n"
            f'<rect x="0.75" y="0.75" width="{WIDTH - 1.5}" height="{height - 1.5:g}" rx="14"'
            f' fill="#0f1115" stroke="#2b3039" stroke-width="1.5"/>\n{body}\n</svg>\n'
        )
