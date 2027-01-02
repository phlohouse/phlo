"""What regulated mode thinks of a service, as the service's own definition says it.

Regulated mode runs only services that somebody has looked at. The package that brings a
service writes the outcome in its definition, with the reason:

```yaml
regulated:
  supported: true
  because: Only the stack's own services reach it.
```

The Compose generator stamps that on the container, so a check that reads the generated
file where the service's package is not installed, as in the API's image, still knows it.
A definition that says nothing was not looked at, which is not the same as a no.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

REGULATED_LABEL = "phlo.regulated"
_YES, _NO = "yes: ", "no: "


@dataclass(frozen=True, slots=True)
class RegulatedSupport:
    """Whether a service fits in regulated mode, and why."""

    supported: bool
    because: str

    @classmethod
    def parse(cls, owner: str, value: Any) -> RegulatedSupport | None:
        """Validate a definition's ``regulated`` block; None when it has none."""
        if value is None:
            return None
        if not isinstance(value, Mapping) or set(value) != {"supported", "because"}:
            raise ValueError(f"{owner}: regulated takes supported and because")
        supported, because = value["supported"], value["because"]
        if not isinstance(supported, bool):
            raise ValueError(f"{owner}: regulated.supported must be true or false")
        if not isinstance(because, str) or not because.strip():
            raise ValueError(f"{owner}: regulated.because must say why")
        return cls(supported, " ".join(because.split()))

    @property
    def label(self) -> str:
        """The value of the container's label. Compose reads ``$`` itself, so it is doubled."""
        return ((_YES if self.supported else _NO) + self.because).replace("$", "$$")

    @classmethod
    def from_container(cls, config: Any) -> RegulatedSupport | None:
        """Read the label of a service in a generated Compose file; None without one."""
        labels = config.get("labels") if isinstance(config, Mapping) else None
        if isinstance(labels, list):
            labels = dict(str(label).partition("=")[::2] for label in labels)
        value = str(labels.get(REGULATED_LABEL, "")) if isinstance(labels, Mapping) else ""
        for supported, prefix in ((True, _YES), (False, _NO)):
            if value.startswith(prefix):
                return cls(supported, value.removeprefix(prefix).replace("$$", "$"))
        return None
