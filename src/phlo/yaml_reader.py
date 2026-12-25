"""Read YAML with libyaml's parser, which is about ten times faster than PyYAML's own.

One `phlo services` command reads hundreds of YAML documents, so the parser decides
how long it takes. PyYAML's wheels include libyaml; a build without it falls back.
"""

from __future__ import annotations

from typing import IO, Any

import yaml

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load_yaml(source: str | bytes | IO[str] | IO[bytes]) -> Any:
    """Parse the first YAML document in ``source`` into plain Python values only."""
    return yaml.load(source, Loader=_Loader)


class _OnceLoader(_Loader):  # type: ignore[misc, valid-type]  # reason: libyaml's loader or PyYAML's
    """Refuses a name that a mapping has twice; PyYAML would quietly keep the last."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: dict[str, yaml.Mark | None] = {}
        for key, _ in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.tag == "tag:yaml.org,2002:merge":
                continue
            if key.value in seen:
                raise yaml.MarkedYAMLError(
                    "while reading a mapping",
                    node.start_mark,
                    f"{key.value} is set twice; keep one of them",
                    key.start_mark,
                )
            seen[key.value] = key.start_mark
        return super().construct_mapping(node, deep=deep)


def load_yaml_once(source: str) -> Any:
    """Like :func:`load_yaml`, for a file people write: a name set twice is an error."""
    return yaml.load(source, Loader=_OnceLoader)
