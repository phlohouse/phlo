"""Shared user-facing CLI output helpers.

``json_envelope`` is the machine-readable contract: every JSON response
carries ``data``, ``warnings``, and ``errors``. Exceptions built here hold
user-facing text only; internal diagnostics go to structured logs instead.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import sys
from collections.abc import Callable, Generator, Mapping, Sequence
from pathlib import Path
from typing import Any

import click

from phlo.cli import show
from phlo.exceptions import redact_sensitive_text


def json_envelope(
    *,
    data: Any = None,
    warnings: Sequence[str] | None = None,
    errors: Sequence[str] | None = None,
    status: str | None = None,
    reason_code: str | None = None,
    next_steps: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Render the shared agent-friendly JSON envelope."""
    return json.dumps(
        {
            "schema_version": 1,
            "status": status or ("error" if errors else "success"),
            "data": data,
            "warnings": list(warnings or ()),
            "errors": list(errors or ()),
            "reason_code": reason_code,
            "next_steps": list(next_steps or ()),
        },
        indent=2,
        sort_keys=True,
    )


#: The ``--json`` option of a command that builds its own structured result.
json_option = click.option(
    "--json", "output_json", is_flag=True, help="Return a structured result."
)


def echo_json(data: Any, *, warnings: Sequence[str] | None = None) -> None:
    """Print a command's structured result (the shared envelope's ``data``)."""
    show.raw(json_envelope(data=data, warnings=warnings))


def only_looks(command: Callable[..., Any]) -> Callable[..., Any]:
    """Let a command that only looks answer without the parts of the project that do not load.

    One dbt model with a mistake in it otherwise keeps people from seeing
    everything else. The warning goes to stderr. Never put this on a command
    that runs or changes something: there the missing part must stop it.
    """

    @functools.wraps(command)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        from phlo.application.discovery import only_looking

        with only_looking(_warn_left_out):
            return command(*args, **kwargs)

    return wrapper


def _warn_left_out(problem: str) -> None:
    show.warning(f"A part of the project does not load and is left out. {problem}")


def json_result(build: Callable[..., Any]) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Give a command that streams a tool's output a ``--json`` result, printed when it succeeds.

    ``build`` receives the command's options (without ``output_json``) and returns
    the result. Put this under ``@json_option`` and above the command's other
    decorators. What the command prints meanwhile is reported as warnings.
    """

    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(function)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            output_json = bool(kwargs.pop("output_json", False))
            outcome = function(*args, **kwargs)
            if output_json:
                echo_json(build(**kwargs))
            return outcome

        return wrapper

    return decorate


@contextlib.contextmanager
def progress_on_stderr(output_json: bool) -> Generator[None]:
    """For ``--json``, send what is printed meanwhile to stderr, tools it runs included.

    Standard output then has only the result, and a page can follow the work as it goes.
    """
    if not output_json:
        yield
        return
    sys.stdout.flush()
    kept = os.dup(1)
    os.dup2(2, 1)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            yield
    finally:
        os.dup2(kept, 1)
        os.close(kept)


def report(
    text: str,
    *,
    output_json: bool,
    facts: show.Facts = (),
    next: show.Next = (),
    **data: Any,
) -> None:
    """Say what a command did: for a person, or as a result with ``data`` for ``--json``.

    ``facts`` and ``next`` are what a person sees below the sentence.
    """
    if output_json:
        echo_json({"message": text, **data})
    else:
        show.done(text, facts, next=next)


def user_error(
    summary: str,
    *,
    missing: str | Path | None = None,
    run: str | None = None,
    details: Mapping[str, Any] | Sequence[str] | None = None,
    reason_code: str = "operation_failed",
    exit_code: int = 1,
) -> click.ClickException:
    """Build a concise, recoverable CLI error.

    The returned exception intentionally contains only user-facing text. Internal
    diagnostics should be logged separately with structured fields.
    """
    lines = [summary]

    if missing is not None:
        lines.extend(["", f"Missing: {missing}"])

    if details:
        lines.append("")
        if isinstance(details, Mapping):
            lines.extend(f"{key}: {value}" for key, value in details.items())
        else:
            lines.extend(str(item) for item in details)

    if run:
        lines.extend(["", f"Run: {run}"])

    error_class = MissingInputError if exit_code == MISSING_INPUT_EXIT_CODE else PhloError
    return error_class("\n".join(lines), reason_code=reason_code, run=run)


class PhloError(click.ClickException):
    """One failure with human text and machine-readable recovery metadata."""

    def __init__(self, message: str, *, reason_code: str, run: str | None = None):
        super().__init__(message)
        self.reason_code = reason_code
        self.next_steps = [{"command": run, "when": "Resolve this error"}] if run else []


#: Exit code for input a non-interactive run must pass explicitly (a usage error).
MISSING_INPUT_EXIT_CODE = 2


class MissingInputError(PhloError):
    """Input or approval a non-interactive run must pass as an option (exit 2)."""

    exit_code = MISSING_INPUT_EXIT_CODE


def _in_ci() -> bool:
    value = os.environ.get("CI", "").strip().lower()
    return value not in {"", "0", "false", "no"}


def is_interactive() -> bool:
    """Whether this run may prompt: the one place that decides it.

    Never with --json or --non-interactive, in CI, or without a terminal on
    stdin. Commands call this (or the helpers below) rather than checking
    ``isatty`` or ``CI`` themselves.
    """
    ctx = click.get_current_context(silent=True)
    if ctx is not None and (ctx.meta.get("phlo_json") or ctx.meta.get("phlo_non_interactive")):
        return False
    if _in_ci():
        return False
    return sys.stdin.isatty()


def has_terminal() -> bool:
    """Whether a child process can be given a terminal.

    A container shell opened with one fails when a script, a pipe or a coding
    agent runs the command, because there is no terminal to hand over.
    """
    return sys.stdin.isatty() and sys.stdout.isatty()


def prompt_value(
    label: str,
    *,
    how: str,
    action: str,
    hide_input: bool = False,
    confirmation_prompt: bool = False,
    default: str | None = None,
) -> str:
    """Prompt for a value, or fail naming the option that supplies it.

    ``how`` is the non-interactive equivalent, such as ``VALUE or --stdin``;
    ``action`` names what was being done, as in ``Can't set NAME without ...``.
    """
    if not is_interactive():
        raise user_error(
            f"Can't {action} without {how} in non-interactive mode.",
            details=[f"Pass {how}, or run this in a terminal to be asked."],
            reason_code="missing_input",
            exit_code=MISSING_INPUT_EXIT_CODE,
        )
    with show.paused():
        return click.prompt(
            label,
            hide_input=hide_input,
            confirmation_prompt=confirmation_prompt,
            default=default,
        )


def prompt_missing(action: str, fields: Sequence[tuple[str | None, str, str]]) -> list[str]:
    """Fill in missing option values by asking, or fail naming every missing option.

    Each field is ``(value, label, option)``, such as ``(domain, "Domain name", "--domain")``.
    Values already given are returned unchanged; without a terminal the command
    fails with exit code 2 and names all the options still needed.
    """
    missing = [option for value, _, option in fields if not value]
    if missing and not is_interactive():
        how = missing[0] if len(missing) == 1 else ", ".join(missing[:-1]) + " and " + missing[-1]
        raise user_error(
            f"Can't {action} without {how} in non-interactive mode.",
            details=[f"Pass {how}, or run this in a terminal to be asked."],
            reason_code="missing_input",
            exit_code=MISSING_INPUT_EXIT_CODE,
        )
    with show.paused():
        return [value or str(click.prompt(label)) for value, label, _ in fields]


def confirm_action(
    message: str,
    *,
    yes: bool = False,
    non_interactive: bool = False,
    abort: bool = False,
) -> bool:
    """Ask before a destructive step; without a terminal, require --yes instead.

    Never waits for an answer with --json, --non-interactive, in CI or when
    stdin is not a terminal: it fails with exit code 2 and says to pass --yes.
    With ``abort=True`` a No answer cancels the command (exit 130).
    """
    if yes:
        return True
    if non_interactive or not is_interactive():
        raise user_error(
            "Confirmation required",
            details=["Review what it will change, then pass --yes to approve it."],
            reason_code="confirmation_required",
            exit_code=MISSING_INPUT_EXIT_CODE,
        )
    with show.paused():
        return click.confirm(message, default=False, abort=abort)


def missing_phlo_project_error() -> click.ClickException:
    """Return the standard error for commands that require `.phlo/`."""
    return user_error(
        "phlo services have not been initialized",
        missing=".phlo/",
        run="phlo services init",
        reason_code="project_not_initialized",
    )


def missing_compose_file_error(compose_file: str | Path) -> click.ClickException:
    """Return the standard error for commands that require generated Compose config."""
    return user_error(
        "phlo services have not been initialized",
        missing=compose_file,
        run="phlo services init",
        reason_code="project_not_initialized",
    )


def no_containers_error() -> click.ClickException:
    """Return the error for commands that work on generated Compose config, in a project without."""
    return user_error(
        "This project runs without containers, so it has no generated files for this command.",
        details=["`phlo services start` uses the packages that are installed now."],
        run="phlo services start",
        reason_code="project_without_containers",
    )


def exclusive_options_error(left: str, right: str) -> click.ClickException:
    """Return the standard error for mutually-exclusive input options."""
    return user_error(
        "choose one input source",
        details=[f"Use either {left} or {right}, not both."],
    )


def missing_query_error(*, command_hint: str) -> click.ClickException:
    """Return the standard error for query commands with no SQL input."""
    return user_error(
        "no SQL query provided",
        details=["Provide an inline query argument or pass --file."],
        run=command_hint,
    )


def file_read_error(path: str | Path) -> click.ClickException:
    """Return the standard error for unreadable command input files."""
    return user_error("could not read file", details={"File": path})


def empty_file_error(path: str | Path) -> click.ClickException:
    """Return the standard error for empty command input files."""
    return user_error("file is empty", details={"File": path})


def command_failed_error(
    command_name: str,
    *,
    exit_code: int | None = None,
    run: str | None = None,
    details: Mapping[str, Any] | Sequence[str] | None = None,
) -> click.ClickException:
    """Return the standard error for external command failures."""
    failure_details: list[str] = []
    if exit_code is not None:
        failure_details.append(f"Exit code: {exit_code}")
    if details:
        if isinstance(details, Mapping):
            failure_details.extend(f"{key}: {value}" for key, value in details.items())
        else:
            failure_details.extend(str(item) for item in details)
    return user_error(f"{command_name} failed", details=failure_details, run=run)


def no_service_here_error(service: str) -> click.ClickException:
    """Return the error for a command that needs a service that only runs in a container."""
    return user_error(
        f"This command needs {service}, which this project does not have: it runs without containers.",
        details=["To get it, move the project to a stack that has it."],
        run="phlo migrate stack lake --check",
        reason_code="project_without_containers",
    )


def service_failed_error(
    message: str, service: str, details: Mapping[str, object] | None = None
) -> click.ClickException:
    """Return the error for a command that failed while it used ``service``.

    In an ``except`` block it says what went wrong too.
    """
    if _without_containers():
        return no_service_here_error(service)
    return user_error(message, details=with_reason(details), run="phlo services status")


def with_reason(details: Mapping[str, object] | None = None) -> dict[str, object]:
    """The details, with what the error that is handled now says."""
    said = str(sys.exception() or "").strip()
    known = dict(details or {})
    return known | {"Reason": redact_sensitive_text(said.splitlines()[0])} if said else known


def refuse_without_containers(service: str) -> None:
    """Stop a command that runs inside the container of ``service`` in a project without any."""
    if _without_containers():
        raise no_service_here_error(service)


def _without_containers() -> bool:
    from phlo.config.project import runs_without_containers

    return runs_without_containers(Path.cwd())


def service_unavailable_error(
    service: str, *, run: str = "phlo services start"
) -> click.ClickException:
    """Return the standard error for commands that need a running service."""
    if _without_containers():
        return no_service_here_error(service)
    return user_error(
        f"{service} is not available",
        details=[f"Make sure the {service} service is running."],
        run=run,
    )


def echo_forwarded_json(stdout: str, stderr: str) -> None:
    """Relay a forwarded ``phlo ... --json`` run as this command's own output.

    A failed child writes nothing to stdout and its error document as the last
    line of stderr; that document becomes this command's result so the JSON
    boundary reports it once. Other stderr lines pass through unchanged.
    """
    lines = stderr.splitlines()
    document = None
    if not stdout.strip() and lines:
        try:
            candidate = json.loads(lines[-1])
        except ValueError:
            candidate = None
        if isinstance(candidate, dict) and "errors" in candidate:
            document = lines.pop()
    for line in lines:
        show.raw(line, err=True)
    if document is not None:
        show.raw(document)
    elif stdout:
        show.raw(stdout, nl=False)
