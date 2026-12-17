"""Deprecation helpers for covered public names.

Every deprecation names the release that removes the name and its replacement
(ADR 0065), counts each use through canonical telemetry so a removal can cite
usage evidence, and is recorded in ``registry/compatibility/register.json``
under the stability policy (ADR 0100). A test cross-checks every call site of
these helpers against that register, so a deprecation cannot ship without an
entry.

Use :func:`warn_deprecated` at a compatibility path, :func:`deprecated` to wrap
a function or class, and :func:`deprecated_attributes` for a module-level alias
served from ``__getattr__``.
"""

from __future__ import annotations

import functools
import re
import warnings
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar, cast

__all__ = [
    "DeprecatedAlias",
    "deprecated",
    "deprecated_option_callback",
    "deprecated_attributes",
    "deprecation_message",
    "warn_deprecated",
]

_RELEASE = re.compile(r"\d+\.\d+\.\d+")
_Target = TypeVar("_Target", bound=Callable[..., Any])


def deprecation_message(subject: str, *, removed_in: str, replacement: str | None) -> str:
    """Return the one warning text every surface uses for a deprecated name."""
    if not _RELEASE.fullmatch(removed_in):
        raise ValueError(f"removed_in must be a release such as 0.21.0, not {removed_in!r}")
    instead = f"Use {replacement} instead." if replacement else "It has no replacement."
    return f"{subject} is deprecated and will be removed in {removed_in}. {instead}"


def _usage_metric_name(subject: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", subject.lower()).strip("_")
    return f"phlo.legacy.{slug}.uses"


def record_deprecated_use(subject: str, *, surface: str) -> None:
    """Count one use of a deprecated name; telemetry failures never reach the caller."""
    from phlo import telemetry

    telemetry.metric(
        _usage_metric_name(subject),
        1,
        unit="1",
        tags={"phlo.deprecated.subject": subject, "phlo.deprecated.surface": surface},
    )


def warn_deprecated(
    subject: str,
    *,
    removed_in: str,
    replacement: str | None,
    stacklevel: int = 2,
) -> None:
    """Warn that ``subject`` is deprecated and count the use.

    ``stacklevel`` follows :func:`warnings.warn`: 2 points at the caller of
    the function that calls this helper.
    """
    message = deprecation_message(subject, removed_in=removed_in, replacement=replacement)
    warnings.warn(message, DeprecationWarning, stacklevel=stacklevel + 1)
    record_deprecated_use(subject, surface="python")


def deprecated(
    subject: str, *, removed_in: str, replacement: str | None
) -> Callable[[_Target], _Target]:
    """Decorate a function or class so each call or instantiation warns."""
    deprecation_message(subject, removed_in=removed_in, replacement=replacement)

    def decorate(target: _Target) -> _Target:
        if isinstance(target, type):
            original_init = target.__init__

            @functools.wraps(original_init)
            def __init__(self: Any, *args: Any, **kwargs: Any) -> None:
                warn_deprecated(subject, removed_in=removed_in, replacement=replacement)
                original_init(self, *args, **kwargs)

            # reason: wrapping a class constructor in place is the point of this helper
            target.__init__ = __init__  # ty: ignore[invalid-assignment]
            return target

        @functools.wraps(target)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            warn_deprecated(subject, removed_in=removed_in, replacement=replacement)
            return target(*args, **kwargs)

        return cast(_Target, wrapper)

    return decorate


@dataclass(frozen=True, slots=True)
class DeprecatedAlias:
    """One module attribute kept for compatibility, resolved on first access."""

    target: Callable[[], Any]
    removed_in: str
    replacement: str


def deprecated_attributes(
    module_name: str, aliases: Mapping[str, DeprecatedAlias]
) -> Callable[[str], Any]:
    """Return a module ``__getattr__`` that serves each alias with a warning.

    Example:
        ```python
        __getattr__ = deprecated_attributes(
            __name__,
            {"old_name": DeprecatedAlias(lambda: new_name, "0.21.0", "phlo.new_name")},
        )
        ```
    """
    for name, alias in aliases.items():
        deprecation_message(
            f"{module_name}.{name}", removed_in=alias.removed_in, replacement=alias.replacement
        )

    def __getattr__(name: str) -> Any:
        alias = aliases.get(name)
        if alias is None:
            raise AttributeError(f"module {module_name!r} has no attribute {name!r}")
        warn_deprecated(
            f"{module_name}.{name}",
            removed_in=alias.removed_in,
            replacement=alias.replacement,
        )
        return alias.target()

    return __getattr__


def deprecated_option_callback(
    subject: str, *, removed_in: str, replacement: str | None
) -> Callable[[Any, Any, Any], Any]:
    """Return a Click option callback that tells the user a flag is deprecated.

    Give the deprecated flag its own parameter name: Click passes an option
    that shares a destination the other option's value, so the callback could
    not tell which flag was typed. Python hides ``DeprecationWarning`` outside ``__main__``, so a command
    line user would never see one: the notice goes to standard error instead.
    The value passes through unchanged.
    """
    message = deprecation_message(subject, removed_in=removed_in, replacement=replacement)

    def callback(ctx: Any, param: Any, value: Any) -> Any:
        del ctx, param
        if value is not None and value != () and value is not False:
            import sys

            print(f"Warning: {message}", file=sys.stderr)
            record_deprecated_use(subject, surface="cli")
        return value

    return callback
