"""Write the documentation's diagrams, or check that the committed ones are current.

Run ``python -m scripts.docs_diagrams`` after a change to a drawing.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .drawings import DRAWINGS

IMAGES = Path(__file__).resolve().parents[2] / "docs" / "images"


def main(argv: list[str] | None = None) -> int:
    """Write every diagram, or with ``--check`` report the ones that differ."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if a file is out of date")
    args = parser.parse_args(argv)
    expected = {IMAGES / f"{name}.svg": draw().render() for name, draw in DRAWINGS.items()}
    if not args.check:
        IMAGES.mkdir(parents=True, exist_ok=True)
        for path, svg in expected.items():
            path.write_text(svg, encoding="utf-8")
        print(f"Wrote {len(expected)} diagrams to {IMAGES}")
        return 0
    stale = [
        path.name
        for path in sorted({*expected, *IMAGES.glob("*.svg")})
        if not path.is_file() or path.read_text(encoding="utf-8") != expected.get(path)
    ]
    if stale:
        print(
            f"Out of date: {', '.join(stale)}. Run python -m scripts.docs_diagrams.",
            file=sys.stderr,
        )
        return 1
    print(f"{len(expected)} diagrams are current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
