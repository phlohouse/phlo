"""Write YAML with libyaml's emitter, which is about six times faster than PyYAML's own.

The two fold long quoted strings at different columns, so use one of them for a
file: a generated Compose file must not change because another command wrote it.
"""

from __future__ import annotations

from typing import Any

import yaml

_Dumper = getattr(yaml, "CSafeDumper", yaml.SafeDumper)


def dump_yaml(data: Any, *, sort_keys: bool = False) -> str:
    """Render plain Python values as a YAML document, in block style."""
    return yaml.dump(data, Dumper=_Dumper, default_flow_style=False, sort_keys=sort_keys)
