"""Change one value in a YAML file that people write, and leave the rest as it is.

Reading a file and writing it again would lose its comments, its order and how
its lines are laid out. These functions find the place in the text and change
only that. A file they cannot change that way is refused, never rewritten.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from textwrap import indent
from typing import Any

import yaml

from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml, yaml_line

Step = str | int


class YamlNotEditable(ValueError):
    """The file is laid out in a way that has to be changed by hand."""


def put(text: str, path: Sequence[Step], value: str) -> str:
    """``text`` with ``value`` at ``path``, whose last step is a key of a mapping."""
    *where, key = path
    holder = _find(text, where)
    if not isinstance(holder, yaml.MappingNode):
        raise YamlNotEditable("There is nothing there to add it to.")
    now = next((node for name, node in holder.value if name.value == key), None)
    expected = _apart(load_yaml(text))
    if now is not None and _at(expected, path) == value:
        return text
    if now is not None:
        start, end = _start(now).index, _end(now)
        block = isinstance(now, yaml.ScalarNode) and now.style in ("|", ">")
        said = yaml_line(value, flow=True) if holder.flow_style else yaml_line(value)
        # ``description:`` with nothing after it has no space for a value either.
        said = f" {said}" if text[start - 1 : start] == ":" else said
        changed = text[:start] + said + ("\n" if block else "") + text[end:]
    elif holder.flow_style:
        at = _end(holder.value[-1][1]) if holder.value else _start(holder).index + 1
        comma = ", " if holder.value else ""
        changed = (
            f"{text[:at]}{comma}{yaml_line(str(key))}: {yaml_line(value, flow=True)}{text[at:]}"
        )
    else:
        if not holder.value:
            raise YamlNotEditable("There is nothing there to add it to.")
        # After the first key, which says what the rest is about.
        line = f"{' ' * _start(holder).column}{yaml_line(str(key))}: {yaml_line(value)}\n"
        changed = _insert(text, _end(holder.value[0][1]), line)
    _at(expected, where)[key] = value
    return _checked(changed, expected)


def add(text: str, path: Sequence[Step], item: Mapping[str, Any]) -> str:
    """``text`` with ``item`` at the end of the list at ``path``, which may not be there yet."""
    *where, key = path
    holder = _find(text, where) if text.strip() else None
    if holder is not None and not isinstance(holder, yaml.MappingNode):
        raise YamlNotEditable("There is nothing there to add it to.")
    now = next((node for name, node in holder.value if name.value == key), None) if holder else None
    lines = dump_yaml([_plain(item)])
    if now is None:
        column = _start(holder).column if holder else 0
        if holder is not None and holder.flow_style:
            raise YamlNotEditable(f"{key} has to be added by hand.")
        block = f"{key}:\n{indent(lines, '  ')}"
        end = _end(holder) if holder else len(text)
        changed = _insert(text, end, indent(block, " " * column))
    elif isinstance(now, yaml.SequenceNode) and now.value and not now.flow_style:
        changed = _insert(text, _end(now), indent(lines, " " * _start(now).column))
    else:
        raise YamlNotEditable(f"{key} is not written as a list with a line for each item.")
    expected = _apart(load_yaml(text) or {})
    _at(expected, where).setdefault(key, []).append(_plain(item))
    return _checked(changed, expected)


def _apart(data: Any) -> Any:
    """A copy in which a part that YAML repeats with ``*name`` is there each time by itself."""
    if isinstance(data, dict):
        return {key: _apart(value) for key, value in data.items()}
    return [_apart(item) for item in data] if isinstance(data, list) else data


def _plain(item: Mapping[str, Any]) -> dict[str, Any]:
    return deepcopy(dict(item))


def _find(text: str, path: Sequence[Step]) -> yaml.Node:
    try:
        # Not libyaml: only PyYAML's own parser says where in the text a value is.
        node = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise YamlNotEditable("The file is not valid YAML.") from exc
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


def _insert(text: str, after: int, lines: str) -> str:
    """Put whole lines behind the line that ``after`` is in."""
    if after and text[after - 1 : after] != "\n":
        newline = text.find("\n", after)
        if newline < 0:
            text, after = f"{text}\n", len(text) + 1
        else:
            after = newline + 1
    return text[:after] + lines + text[after:]


def _checked(changed: str, expected: Any) -> str:
    try:
        same = load_yaml(changed) == expected
    except yaml.YAMLError:
        same = False
    if not same:
        raise YamlNotEditable("The file is laid out in a way that has to be changed by hand.")
    return changed


__all__ = ["YamlNotEditable", "add", "put"]
