"""CLI command authorization wrappers.

Provides decorators and wrapper functions to enforce authorization
on mutation commands through the CLI regulated surface adapter.

Usage:
    from phlo.cli.authorization import require_mutation_authorization

    @click.command("start")
    @click.option(...)
    @require_mutation_authorization("services.start")
    def start_cmd(...):
        ...

Or use the enforce_mutation context manager for more control:
    from phlo.cli.authorization import enforce_mutation_context

    def some_mutation_handler():
        with enforce_mutation_context("services.start", resource_id="my-service"):
            # mutation logic
            pass
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar

from phlo.cli.command_log import record_command
from phlo.cli.output import user_error
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable

logger = get_logger(__name__)

P = ParamSpec("P")
T = TypeVar("T")


def require_mutation_authorization(
    command: str,
    resource_id: str | Callable[[Any], str] | None = None,
    when: Callable[[dict[str, Any]], bool] | None = None,
) -> Callable[[Callable[P, T]], Callable[P, T]]:
    """Decorator that enforces authorization on a mutation Click command.

    Resolves the principal from the environment and enforces through core,
    exiting when denied. A command that may run is written to the project's audit
    log, with or without regulated mode. ``resource_id`` may be None (command as id), a static
    string, or a callable receiving the click.Context. ``when`` optionally
    gates enforcement on the callback kwargs; a broken predicate enforces
    rather than bypasses authorization.

    Example:
        @click.command("start")
        @click.option("-d", "--detach", is_flag=True)
        @require_mutation_authorization("services.start", resource_id=lambda ctx: ctx.params.get("service"))
        def start_cmd(detach, service):
            ...
    """

    def decorator(fn: Callable[P, T]) -> Callable[P, T]:
        @functools.wraps(fn)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            if when is not None:
                # A broken predicate enforces rather than bypasses authorization.
                try:
                    should_enforce = when(dict(kwargs))
                except Exception:
                    should_enforce = True
                if not should_enforce:
                    return fn(*args, **kwargs)

            resolved_resource_id: str | None = None
            if resource_id is None:
                resolved_resource_id = None
            elif isinstance(resource_id, str):
                resolved_resource_id = resource_id
            else:
                try:
                    resolved_resource_id = resource_id(kwargs.get("ctx"))
                except Exception:
                    resolved_resource_id = command

            if not check_cli_surface_active():
                record_command(command, resolved_resource_id)
                return fn(*args, **kwargs)

            from phlo.cli.authorization import get_cli_adapter

            adapter = get_cli_adapter()
            result = adapter.enforce_mutation(command, resolved_resource_id)

            if not result.allowed:
                logger.warning(
                    "cli_command_authorization_denied",
                    command=command,
                    reason_code=result.reason_code,
                    explanation=result.explanation,
                )
                msg = f"Authorization denied for '{command}'"
                if result.explanation:
                    msg += f": {result.explanation}"
                raise user_error(msg, reason_code=result.reason_code or "authorization_denied")

            record_command(command, resolved_resource_id)
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def enforce_surface_mutation_authorization(
    command: str,
    adapter_getter: Callable[[], Any],
    resource_id: str | None = None,
) -> None:
    """Enforce a package CLI mutation command when regulated mode is active, and record it."""
    if not check_cli_surface_active():
        record_command(command, resource_id)
        return

    adapter = adapter_getter()
    result = adapter.enforce_mutation(command, resource_id)
    if result.allowed:
        record_command(command, resource_id)
        return

    logger.warning(
        "cli_surface_command_authorization_denied",
        command=command,
        reason_code=result.reason_code,
        explanation=result.explanation,
    )
    msg = f"Authorization denied for '{command}'"
    if result.explanation:
        msg += f": {result.explanation}"
    raise user_error(msg, reason_code=result.reason_code or "authorization_denied")


def check_cli_surface_active() -> bool:
    """Check if the CLI surface is active and regulated mode is enabled.

    Detection failure counts as not regulated, so commands run without
    enforcement rather than being blocked by an unrelated error.
    """
    try:
        from phlo.security.mode import is_regulated

        return is_regulated()
    except Exception:
        return False
