"""What to say when a command needs a service, or Docker, and nothing answers."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.cli.output import no_containers_error, user_error

if TYPE_CHECKING:
    import click


def unreachable(exc: Exception) -> click.ClickException | None:
    """The error for a service or a container engine that did not answer, or None."""
    if isinstance(
        exc, _loaded("phlo.infrastructure.container_backend", "ContainerRuntimeUnavailable")
    ):
        return _no_engine(exc)
    if not isinstance(
        exc,
        (
            ConnectionRefusedError,
            *_loaded("httpx", "ConnectError", "ConnectTimeout"),
            *_loaded("requests", "ConnectionError"),
        ),
    ):
        return None
    try:
        # httpx raises when the error has no request.
        address = str(getattr(getattr(exc, "request", None), "url", "") or "")
    except RuntimeError:
        address = ""
    where = f" at {address}" if address else ""
    return user_error(
        f"A service that this command needs does not answer{where}.",
        run="phlo services status",
        reason_code="service_unreachable",
    )


def _loaded(module: str, *names: str) -> tuple[type[BaseException], ...]:
    """Classes of a module, if it was imported: without it nobody raised them."""
    found = sys.modules.get(module)
    return tuple(getattr(found, name) for name in names) if found else ()


def _no_engine(exc: Exception) -> click.ClickException:
    from phlo.config.project import runs_without_containers

    if runs_without_containers(Path.cwd()):
        return no_containers_error()
    return user_error(str(exc), reason_code="container_runtime_unavailable")
