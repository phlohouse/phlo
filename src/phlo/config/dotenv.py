"""The one way phlo reads and writes ``NAME=value`` files.

The rules are those Docker Compose applies to the same files, so a value is the
same in a command, in a setting and in a service:

* ``export NAME=value`` sets ``NAME``; a byte order mark is ignored;
* a value in single quotes is taken as it stands, with ``\\'`` for a quote;
* in double quotes ``\\\\``, ``\\"``, ``\\$``, ``\\n``, ``\\r`` and ``\\t`` are escapes;
* without quotes, `` #`` starts a comment.

One thing differs on purpose: phlo never fills in ``$NAME`` from other variables.
A value phlo writes is quoted where Compose would change it.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

_SINGLE = re.compile(r"'((?:[^'\\]|\\.)*)'\s*(?:#.*)?$")
_DOUBLE = re.compile(r'"((?:[^"\\]|\\.)*)"\s*(?:#.*)?$')
_COMMENT = re.compile(r"(?:^|\s)#.*$")
_ESCAPE = re.compile(r"\\([\\\"$nrt])")
_ESCAPED = {"n": "\n", "r": "\r", "t": "\t"}
# What no reader of these files treats specially.
_PLAIN = re.compile(r"(?:[^\s'\"$#\\`][^\s'\"$\\`]*)?")


def _assignment(line: str) -> tuple[str, str] | None:
    """The name and the text after ``=`` of a line, or None when it sets nothing."""
    text = line.strip()
    if not text or text.startswith("#") or "=" not in text:
        return None
    name, _, value = text.partition("=")
    name = name.strip()
    if name.startswith("export") and name[6:7].isspace():
        name = name[6:].strip()
    return (name, value.strip()) if name else None


def value_of(text: str) -> str:
    """The value that ``text``, what a file has after ``NAME=``, stands for."""
    if match := _SINGLE.match(text):
        return match.group(1).replace("\\'", "'")
    if match := _DOUBLE.match(text):
        return _ESCAPE.sub(
            lambda found: _ESCAPED.get(found.group(1), found.group(1)), match.group(1)
        )
    if text[:1] in {"'", '"'}:
        return text  # A quote that is never closed is part of the value.
    return _COMMENT.sub("", text).rstrip()


def text_of(value: str) -> str:
    """What to write after ``NAME=`` so that ``value`` is read back unchanged."""
    if _PLAIN.fullmatch(value):
        return value
    if "'" not in value and not value.endswith("\\") and "\n" not in value and "\r" not in value:
        return f"'{value}'"
    escaped = re.sub(r'([\\"$])', r"\\\1", value).replace("\n", "\\n").replace("\r", "\\r")
    return f'"{escaped}"'


def parse_dotenv(text: str, *, as_written: bool = False) -> dict[str, str]:
    """The variables ``text`` sets; ``as_written`` keeps quotes, escapes and comments."""
    values: dict[str, str] = {}
    for line in text.removeprefix("\ufeff").split("\n"):
        if found := _assignment(line):
            name, written = found
            values[name] = written if as_written else value_of(written)
    return values


def edit_dotenv(text: str, values: Mapping[str, str]) -> str:
    """Change ``text`` to set exactly ``values``; other lines and comments stay as they are."""
    left = dict(values)
    last = {
        found[0]: index
        for index, line in enumerate(text.removeprefix("\ufeff").split("\n"))
        if (found := _assignment(line))
    }
    lines: list[str] = []
    for index, line in enumerate(text.removeprefix("\ufeff").split("\n")):
        found = _assignment(line)
        if found is None:
            lines.append(line)
            continue
        name, written = found
        # Of a name set twice the last one counts, so only that one is kept.
        if name not in left or last[name] != index:
            continue
        value = left.pop(name)
        lines.append(line if value_of(written) == value else f"{name}={text_of(value)}")
    while lines and not lines[-1].strip():
        lines.pop()
    lines.extend(f"{name}={text_of(value)}" for name, value in left.items())
    return "\n".join(lines) + ("\n" if lines else "")
