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
