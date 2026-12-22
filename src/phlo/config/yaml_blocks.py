"""Edit phlo.yaml without disturbing the parts of the file that did not change.

phlo.yaml is the user's file: it carries their comments, notes and layout.
Commands that change a setting rewrite only the lines of the keys whose values
changed, descending into nested mappings, so every comment outside a changed
value survives. ``render_changes`` checks its own result and falls back to a
plain dump only when the file's layout cannot be edited in place.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import yaml

from phlo.yaml_reader import load_yaml

_MISSING = object()
_KEY = re.compile(r"""^(?P<indent>[ ]*)(?P<key>"[^"]*"|'[^']*'|[^\s#'"][^:#]*?)[ ]*:(?:[ ]|$)""")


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


def render_changes(text: str, updated: Mapping[str, Any]) -> str:
    """Return ``text`` (a phlo.yaml) changed to hold ``updated``, keeping its comments.

    Only the lines of keys whose values differ are rewritten; nested mappings
    are edited key by key. The result is checked: it must load as ``updated``.
    A file whose layout cannot be edited in place (flow style, anchors, keys
    split over lines) is written as a plain dump of ``updated`` instead.
    """
    try:
        original = load_yaml(text) if text.strip() else None
    except yaml.YAMLError:
        original = None
    if not isinstance(original, dict):
        return _dump(updated)
    if original == dict(updated):
        return text
    lines = text.splitlines()
    try:
        edited = _edit_mapping(lines, 0, len(lines), 0, original, updated)
    except _CannotEdit:
        return _dump(updated)
    result = "\n".join(edited).rstrip("\n") + "\n"
    try:
        if load_yaml(result) == dict(updated):
            return result
    except yaml.YAMLError:
        pass
    return _dump(updated)


class _CannotEdit(Exception):
    """The layout around a changed key cannot be edited line by line."""


def _dump(value: Mapping[str, Any]) -> str:
    return yaml.safe_dump(dict(value), sort_keys=False)


def _render(key: str, value: Any, indent: int) -> list[str]:
    rendered = yaml.safe_dump({key: value}, sort_keys=False).rstrip("\n").splitlines()
    return [" " * indent + line for line in rendered]


def _parse_key(line: str) -> tuple[int, str] | None:
    match = _KEY.match(line)
    if match is None:
        return None
    try:
        key = load_yaml(match["key"])
    except yaml.YAMLError:
        return None
    return len(match["indent"]), str(key)


def _keys_in(lines: list[str], start: int, end: int, indent: int) -> dict[str, tuple[int, int]]:
    """Map each key written at ``indent`` within ``lines[start:end]`` to its line range."""
    found: dict[str, tuple[int, int]] = {}
    current: str | None = None
    for index in range(start, end):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        width = len(line) - len(line.lstrip(" "))
        if width < indent:
            raise _CannotEdit
        if width > indent:
            continue
        if stripped.startswith("- "):
            # A list item at this indent belongs to the key above it.
            continue
        parsed = _parse_key(line)
        if parsed is None or parsed[1] in found:
            raise _CannotEdit
        if current is not None:
            found[current] = (found[current][0], index)
        current = parsed[1]
        found[current] = (index, end)
    if current is not None:
        found[current] = (found[current][0], _trim(lines, found[current][0], found[current][1]))
    for key, (first, last) in list(found.items()):
        found[key] = (first, _trim(lines, first, last))
    return found


def _trim(lines: list[str], start: int, end: int) -> int:
    """Leave trailing blank lines and comments to whatever follows a block."""
    while end > start + 1 and (
        not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")
    ):
        end -= 1
    return end


def _child_indent(lines: list[str], start: int, end: int) -> int | None:
    for index in range(start + 1, end):
        stripped = lines[index].strip()
        if stripped and not stripped.startswith("#"):
            return len(lines[index]) - len(lines[index].lstrip(" "))
    return None


def _edit_mapping(
    lines: list[str],
    start: int,
    end: int,
    indent: int,
    original: Mapping[str, Any],
    updated: Mapping[str, Any],
) -> list[str]:
    """Return ``lines[start:end]`` edited from ``original`` to ``updated``."""
    if any(not isinstance(key, str) for key in [*original, *updated]):
        raise _CannotEdit
    if [key for key in original if key in updated] != [key for key in updated if key in original]:
        # Reordered keys: let the caller rewrite this mapping whole.
        raise _CannotEdit
    positions = _keys_in(lines, start, end, indent)
    if set(positions) != set(original):
        raise _CannotEdit
    region = lines[start:end]
    # Apply edits from the bottom up so earlier line numbers stay valid.
    edits: list[tuple[int, int, list[str]]] = []
    for key, (first, last) in positions.items():
        new = updated.get(key, _MISSING)
        old = original[key]
        if new is _MISSING:
            edits.append((first, last, []))
        elif new != old:
            edits.append((first, last, _edit_value(lines, first, last, indent, key, old, new)))
    appended = [key for key in updated if key not in original]
    if appended:
        tail = _trim(lines, start, end) if positions else end
        additions = [line for key in appended for line in _render(key, updated[key], indent)]
        if indent == 0 and tail > start and lines[tail - 1].strip():
            additions = ["", *additions]
        edits.append((tail, tail, additions))
    # Bottom up, so earlier line numbers stay valid; an append sorts last.
    for first, last, replacement in sorted(edits, key=lambda edit: edit[0], reverse=True):
        region[first - start : last - start] = replacement
    return _splice(lines, start, end, region)


def _splice(lines: list[str], start: int, end: int, region: list[str]) -> list[str]:
    return region if (start, end) == (0, len(lines)) else [*lines[:start], *region, *lines[end:]]


def _edit_value(
    lines: list[str], first: int, last: int, indent: int, key: str, old: Any, new: Any
) -> list[str]:
    """The lines for ``key`` changed from ``old`` to ``new``, nested comments kept."""
    head = lines[first]
    after_colon = head.split(":", 1)[1].split("#", 1)[0].strip() if ":" in head else ""
    child = _child_indent(lines, first, last)
    if (
        isinstance(old, dict)
        and isinstance(new, dict)
        and old
        and not after_colon
        and child is not None
        and child > indent
    ):
        try:
            inner = _edit_mapping(lines[first + 1 : last], 0, last - first - 1, child, old, new)
        except _CannotEdit:
            return _render(key, new, indent)
        return [head, *inner]
    return _render(key, new, indent)
