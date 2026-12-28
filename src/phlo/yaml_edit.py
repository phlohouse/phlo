"""Change values in a YAML file that people write, and leave the rest as it is.

Reading a file and writing it again would lose its comments, its order and how
its lines are laid out. These functions find the place in the text and change
only that. A file they cannot change that way is refused, never rewritten.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from textwrap import indent
from typing import Any

import yaml

from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml, yaml_line

Step = str | int


class YamlNotEditable(ValueError):
    """The file is laid out in a way that has to be changed by hand."""


@dataclass(frozen=True)
class Put:
    """``value`` at ``path``, whose last step is a key of a mapping."""

    path: Sequence[Step]
    value: str | int | bool | None


@dataclass(frozen=True)
class Add:
    """``items`` at the end of the list at ``path``, which may not be there yet."""

    path: Sequence[Step]
    items: Sequence[Mapping[str, Any]]


@dataclass(frozen=True)
class _Splice:
    start: int
    end: int
    text: str
    # Whole lines, which cannot start in the middle of one.
    lines: bool = False


def put(text: str, path: Sequence[Step], value: str | int | None) -> str:
    """``text`` with ``value`` at ``path``, whose last step is a key of a mapping."""
    return edit(text, [Put(path, value)])


def add(text: str, path: Sequence[Step], item: Mapping[str, Any]) -> str:
    """``text`` with ``item`` at the end of the list at ``path``, which may not be there yet."""
    return edit(text, [Add(path, [item])])


def edit(text: str, edits: Iterable[Put | Add]) -> str:
    """``text`` with all of ``edits``, each to another place that is there already.

    It reads and checks the file once, since that takes the longest.
    """
    top = _composed(text) if text.strip() else None
    expected = _apart(load_yaml(text) or {})
    splices = []
    for one in edits:
        splice = _put(text, top, one, expected) if isinstance(one, Put) else _add(text, top, one)
        if splice is None:
            continue
        splices.append(splice)
        *where, key = one.path
        if isinstance(one, Put):
            _at(expected, where)[key] = one.value
        else:
            _at(expected, where).setdefault(key, []).extend(map(_plain, one.items))
    return _checked(_spliced(text, splices), expected) if splices else text


def _put(text: str, top: yaml.Node | None, one: Put, expected: Any) -> _Splice | None:
    *where, key = one.path
    value = one.value
    holder = _find(top, where)
    if not isinstance(holder, yaml.MappingNode):
        raise YamlNotEditable("There is nothing there to add it to.")
    now = next((node for name, node in holder.value if name.value == key), None)
    if now is not None and _at(expected, one.path) == value:
        return None
    if now is not None:
        start, end = _start(now).index, _end(now)
        block = isinstance(now, yaml.ScalarNode) and now.style in ("|", ">")
        said = yaml_line(value, flow=True) if holder.flow_style else yaml_line(value)
        # ``description:`` with nothing after it has no space for a value either.
        said = f" {said}" if text[start - 1 : start] == ":" else said
        return _Splice(start, end, said + ("\n" if block else ""))
    if holder.flow_style:
        at = _end(holder.value[-1][1]) if holder.value else _start(holder).index + 1
        comma = ", " if holder.value else ""
        said = f"{comma}{yaml_line(str(key))}: {yaml_line(value, flow=True)}"
        return _Splice(at, at, said)
    if not holder.value:
        raise YamlNotEditable("There is nothing there to add it to.")
    # After the first key, which says what the rest is about.
    line = f"{' ' * _start(holder).column}{yaml_line(str(key))}: {yaml_line(value)}\n"
    return _behind(text, _end(holder.value[0][1]), line)


def _add(text: str, top: yaml.Node | None, one: Add) -> _Splice:
    *where, key = one.path
    holder = _find(top, where) if top is not None else None
    if holder is not None and not isinstance(holder, yaml.MappingNode):
        raise YamlNotEditable("There is nothing there to add it to.")
    now = next((node for name, node in holder.value if name.value == key), None) if holder else None
    lines = dump_yaml([_plain(item) for item in one.items])
    if now is None:
        column = _start(holder).column if holder else 0
        if holder is not None and holder.flow_style:
            raise YamlNotEditable(f"{key} has to be added by hand.")
        block = f"{key}:\n{indent(lines, '  ')}"
        end = _end(holder) if holder else len(text)
        return _behind(text, end, indent(block, " " * column))
    if isinstance(now, yaml.SequenceNode) and now.value and not now.flow_style:
        return _behind(text, _end(now), indent(lines, " " * _start(now).column))
    raise YamlNotEditable(f"{key} is not written as a list with a line for each item.")


def _apart(data: Any) -> Any:
    """A copy in which a part that YAML repeats with ``*name`` is there each time by itself."""
    if isinstance(data, dict):
        return {key: _apart(value) for key, value in data.items()}
    return [_apart(item) for item in data] if isinstance(data, list) else data


def _plain(item: Mapping[str, Any]) -> dict[str, Any]:
    return deepcopy(dict(item))


def _composed(text: str) -> yaml.Node | None:
    try:
        # Not libyaml: only PyYAML's own parser says where in the text a value is.
        return yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise YamlNotEditable("The file is not valid YAML.") from exc


def _find(node: yaml.Node | None, path: Sequence[Step]) -> yaml.Node:
    for step in path:
        if isinstance(node, yaml.MappingNode):
            node = next((value for name, value in node.value if name.value == step), None)
        elif isinstance(node, yaml.SequenceNode) and isinstance(step, int):
            node = node.value[step] if -len(node.value) <= step < len(node.value) else None
        else:
            node = None
    if node is None:
        raise YamlNotEditable(f"{'.'.join(map(str, path)) or 'The content'} is not in the file.")
    return node


def _at(data: Any, path: Sequence[Step]) -> Any:
    for step in path:
        data = data[step]
    return data


def _start(node: yaml.Node) -> yaml.Mark:
    if node.start_mark is None:
        raise YamlNotEditable("The file does not say where its lines are.")
    return node.start_mark


def _end(node: yaml.Node) -> int:
    """Where the node's own text ends. PyYAML counts the comments after a block as part of it."""
    if isinstance(node, yaml.CollectionNode) and not node.flow_style and node.value:
        last = node.value[-1]
        return _end(last[1] if isinstance(last, tuple) else last)
    return node.end_mark.index


def _behind(text: str, after: int, lines: str) -> _Splice:
    """Whole lines behind the line that ``after`` is in."""
    if after and text[after - 1 : after] != "\n":
        newline = text.find("\n", after)
        after = len(text) if newline < 0 else newline + 1
    return _Splice(after, after, lines, lines=True)


def _spliced(text: str, splices: Sequence[_Splice]) -> str:
    parts: list[str] = []
    at = 0
    # Those for the same place stay in the order that they were asked for.
    for splice in sorted(splices, key=lambda one: one.start):
        if splice.start < at:
            raise YamlNotEditable("The file is laid out in a way that has to be changed by hand.")
        parts.append(text[at : splice.start])
        before = next((part for part in reversed(parts) if part), "")
        if splice.lines and before and not before.endswith("\n"):
            parts.append("\n")
        parts.append(splice.text)
        at = splice.end
    return "".join([*parts, text[at:]])


def _checked(changed: str, expected: Any) -> str:
    try:
        same = load_yaml(changed) == expected
    except yaml.YAMLError:
        same = False
    if not same:
        raise YamlNotEditable("The file is laid out in a way that has to be changed by hand.")
    return changed


__all__ = ["Add", "Put", "YamlNotEditable", "add", "edit", "put"]
