"""Write YAML with libyaml's emitter, which is about six times faster than PyYAML's own.

The two fold long quoted strings at different columns, so use one of them for a
file: a generated Compose file must not change because another command wrote it.
"""

from __future__ import annotations

from typing import Any

import yaml

_Dumper = getattr(yaml, "CSafeDumper", yaml.SafeDumper)


def yaml_line(value: str | int | None, *, flow: bool = False) -> str:
    """Render a value as one line that YAML reads back as the same one.

    ``flow`` gives a line that also holds between braces, where a comma ends a value.
    """
    said = yaml.dump(
        [value], Dumper=_Dumper, default_flow_style=flow, allow_unicode=True, width=1 << 30
    ).strip()
    return said[1:-1] if flow else said.removeprefix("- ")


def dump_yaml(data: Any, *, sort_keys: bool = False) -> str:
    """Render plain Python values as a YAML document, in block style."""
    return yaml.dump(
        data, Dumper=_Dumper, default_flow_style=False, allow_unicode=True, sort_keys=sort_keys
    )
