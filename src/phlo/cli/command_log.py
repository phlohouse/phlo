"""Write commands that change something to the project's audit log."""

from __future__ import annotations

import sys
from datetime import UTC, datetime

import click

from phlo.audit.operations import append_operation, operations_log
from phlo.cli._local_user import local_user
from phlo.config.env import resolve_project_root
from phlo.exceptions import is_sensitive_key, redact_sensitive_text
from phlo.logging import get_logger

logger = get_logger(__name__)

_LONGEST_ARGUMENT = 500


def record_command(operation: str, target: str | None = None) -> None:
    """Write down, when it ends, that this user ran a command that changes something.

    The record says whether the command failed, since it may have changed part of
    what it was asked to. Outside a project there is no log. A log that cannot be
    written does not fail the command.
    """
    root = resolve_project_root()
    given = _arguments()
    named = target if target != operation else None
    record = {
        "surface": "cli",
        "operation": operation,
        "target": named or next(iter(given.values()), operation),
        "dry_run": False,
        "subject": local_user(),
        "payload": {"arguments": given} if given else {},
    }

    def write() -> None:
        failed = _failed(sys.exc_info()[1])
        # A refusal must not make the folder by which phlo knows a project that is set up.
        if not (root / "phlo.yaml").is_file() or (failed and not (root / ".phlo").is_dir()):
            return
        ended = {
            "timestamp": datetime.now(UTC).isoformat(),
            "result": {"status": "failed" if failed else "succeeded"},
        }
        try:
            append_operation(operations_log(root), record | ended)
        except OSError as exc:
            logger.warning("command_not_in_audit_log", operation=operation, error=str(exc))

    context = click.get_current_context(silent=True)
    if context is None:
        write()
    else:
        context.call_on_close(write)


def _failed(error: BaseException | None) -> bool:
    """Whether a command ended in an error; ``exit(0)`` is an exception too."""
    if isinstance(error, click.exceptions.Exit):
        return error.exit_code != 0
    if isinstance(error, SystemExit):
        return error.code not in (None, 0)
    return error is not None


def _arguments() -> dict[str, str]:
    """What was typed after the command, without options, secrets or passwords."""
    context = click.get_current_context(silent=True)
    if context is None:
        return {}
    given = {}
    for parameter in context.command.params:
        name = parameter.name or ""
        value = context.params.get(name)
        if not isinstance(parameter, click.Argument) or value in (None, (), ""):
            continue
        if name == "value" or is_sensitive_key(name):
            given[name] = "<redacted>"
            continue
        text = " ".join(str(item) for item in value) if isinstance(value, tuple) else str(value)
        given[name] = redact_sensitive_text(text)[:_LONGEST_ARGUMENT]
    return given
