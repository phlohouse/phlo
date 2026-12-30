"""Option checks shared by the file export destinations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def reject_unknown(options: Mapping[str, Any], allowed: Iterable[str]) -> None:
    """Raise ValueError naming any option key the destination does not read."""
    unknown = sorted(set(options) - set(allowed))
    if unknown:
        raise ValueError(
            f"unknown setting(s) {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})"
        )


def text_option(options: Mapping[str, Any], key: str) -> str | None:
    """A string option, stripped; None when absent or empty."""
    value = options.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    return value.strip() or None


def bool_option(options: Mapping[str, Any], key: str, default: bool) -> bool:
    """A true/false option."""
    value = options.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be true or false")
    return value
