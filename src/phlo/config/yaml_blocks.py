"""Edit one top-level block of phlo.yaml without disturbing the rest of the file."""

from __future__ import annotations

from typing import Any

import yaml


def replace_top_level_block(text: str, key: str, value: dict[str, Any] | None) -> str:
    """Replace (or append, or with an empty value remove) one top-level YAML block.

    Only that block's lines change, so the rest of the file keeps its comments.
    """
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(f"{key}:")), None)
    rendered = (
        yaml.safe_dump({key: value}, sort_keys=False).rstrip("\n").splitlines() if value else []
    )
    if start is None:
        if not rendered:
            return text
        return f"{text.rstrip()}\n\n" + "\n".join(rendered) + "\n"
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end][:1] in (" ", "\t")):
        end += 1
    # Leave trailing blank lines to the next block.
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    merged = [*lines[:start], *rendered, *lines[end:]]
    return "\n".join(merged).rstrip("\n") + "\n"
