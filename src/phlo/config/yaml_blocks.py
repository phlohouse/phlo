"""Edit phlo.yaml without disturbing the parts of the file that did not change.

phlo.yaml is the user's file: it carries their comments, notes and layout.
Commands that change a setting rewrite only the lines of the keys whose values
changed, descending into nested mappings and lists, so every comment outside a
changed value survives. ``render_changes`` checks its own result and falls back to a
plain dump only when the file's layout cannot be edited in place.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from itertools import takewhile
from typing import Any

import yaml

from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

_MISSING = object()
_KEY = re.compile(r"""^(?P<indent>[ ]*)(?P<key>"[^"]*"|'[^']*'|[^\s#'"][^:#]*?)[ ]*:(?:[ ]|$)""")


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
    mark = "\ufeff" if text.startswith("\ufeff") else ""
    lines = text.removeprefix(mark).splitlines()
    start = _content_start(lines)
    above, lines = lines[:start], lines[start:]
    try:
        edited = _edit_mapping(lines, 0, len(lines), 0, original, updated)
    except _CannotEdit:
        return _dump(updated)
    result = mark + "\n".join([*above, *edited]).rstrip("\n") + "\n"
    try:
        if (load_yaml(result) or {}) == dict(updated):
            return result
    except yaml.YAMLError:
        pass
    return _dump(updated)


def _content_start(lines: list[str]) -> int:
    """The line below ``---``, which may start a document, or the first one without it."""
    for at, line in enumerate(lines):
        if line.split("#", 1)[0].rstrip() == "---":
            return at + 1
        if line.strip() and not line.startswith(("#", "%")):
            return 0
    return 0


class _CannotEdit(Exception):
    """The layout around a changed key cannot be edited line by line."""


def _dump(value: Mapping[str, Any]) -> str:
    return dump_yaml(dict(value))


def _render(key: str, value: Any, indent: int) -> list[str]:
    rendered = dump_yaml({key: value}).rstrip("\n").splitlines()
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
    if isinstance(old, list) and isinstance(new, list) and old and new and not after_colon:
        try:
            return [head, *_edit_list(lines[first + 1 : last], old, new)]
        except _CannotEdit:
            return _render(key, new, indent)
    rendered = _render(key, new, indent)
    if len(rendered) == 1 or rendered[0].endswith(":"):
        rendered[0] += _comment_after(head, only_key=not after_colon)
    return rendered


def _comment_after(line: str, *, only_key: bool) -> str:
    """The comment at the end of a ``key: value`` line, with the spaces before it."""
    try:
        written = [token for token in yaml.scan(line) if isinstance(token, yaml.ScalarToken)]
    except yaml.YAMLError:
        return ""  # The value goes on below, or is not a plain one.
    if len(written) != (1 if only_key else 2):
        return ""
    rest = line[written[-1].end_mark.column :]
    rest = rest.lstrip(" ").removeprefix(":") if only_key else rest
    return rest if rest.lstrip().startswith("#") else ""


def _edit_list(lines: list[str], old: list[Any], new: list[Any]) -> list[str]:
    """The lines of a list changed from ``old`` to ``new``; items that stay keep theirs."""
    indent = next(
        (len(line) - len(line.lstrip(" ")) for line in lines if line.lstrip().startswith("- ")), 0
    )
    starts = [at for at, line in enumerate(lines) if line.startswith(" " * indent + "- ")]
    if len(starts) != len(old):
        raise _CannotEdit
    # A comment above an item is about that item, so it goes where the item goes.
    for at, start in enumerate(starts):
        while start > 0 and lines[start - 1].lstrip().startswith("#"):
            start -= 1
        starts[at] = start
    spans = [lines[a:b] for a, b in zip(starts, [*starts[1:], len(lines)], strict=True)]
    kept = _kept_items(old, new)
    result = lines[: starts[0]]
    for at, item in enumerate(new):
        was = kept.get(at)
        if was is not None and repr(old[was]) == repr(item):
            result += spans[was]
            continue
        if was is not None:
            result += takewhile(lambda line: line.lstrip().startswith("#"), spans[was])
        rendered = dump_yaml([item]).rstrip("\n").splitlines()
        result += [" " * indent + line for line in rendered]
    return result


def _kept_items(old: list[Any], new: list[Any]) -> dict[int, int]:
    """Which old item each new one is: the same one, or else the one most like it."""
    kept: dict[int, int] = {}
    left = dict(enumerate(old))
    for at, item in enumerate(new):
        same = next((was for was, one in left.items() if repr(one) == repr(item)), None)
        if same is not None:
            kept[at] = same
            del left[same]
    for at, item in enumerate(new):
        if at in kept:
            continue
        alike = [was for was, one in left.items() if _identity(one) == _identity(item)]
        if alike:
            kept[at] = max(alike, key=lambda was: _in_common(left[was], item))
            del left[kept[at]]
    return kept


def _in_common(one: Any, other: Any) -> int:
    if not isinstance(one, Mapping) or not isinstance(other, Mapping):
        return 0
    return sum(key in other and other[key] == value for key, value in one.items())


def _identity(item: Any) -> str:
    """What tells an item from the others: its first setting, such as its name."""
    return repr(next(iter(item.items()), None) if isinstance(item, Mapping) else item)
