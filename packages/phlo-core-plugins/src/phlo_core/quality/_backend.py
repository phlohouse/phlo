"""Resolve the registered quality backend; shared by the check plugins."""

from __future__ import annotations

from typing import Any

from phlo.application.discovery import require_capability


def create_check(kind: str, **parameters: Any) -> Any:
    """Build a check of ``kind`` through the registered ``quality_backend`` capability."""
    backend = require_capability(
        "quality_backend",
        needed_for=f"The {kind!r} quality check",
        install_hint="install a quality provider such as phlo-pandera",
    ).provider
    return backend.create_check(kind, **parameters)
