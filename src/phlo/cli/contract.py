"""Shared invocation boundary for human and machine CLI clients.

Commands still own their data and human presentation. This boundary selects a
command's explicit JSON renderer, normalizes legacy JSON documents, and renders
parse, authorization, and execution failures through the same envelope. Every
command takes ``--json``: one with its own structured result prints it; any
other has what it printed captured (child processes included) and returned as
``data.output``. In JSON mode nothing is written to stderr on success (what a
command wrote there becomes ``warnings``) and a failure is one line on stderr.
Commands that stream or talk interactively refuse ``--json`` before running.
A child's ``--json`` after ``--`` is not a phlo option.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import json
import logging
import os
import re
import sys
import tempfile
from collections.abc import Callable, Generator, Sequence
from typing import Any, cast
from weakref import WeakSet

import click

from phlo.cli import show
from phlo.cli.output import json_envelope, user_error
from phlo.cli.unreachable import unreachable
from phlo.config.secrets import MissingSecretError
from phlo.hostjobs.lines import JSON_LINES_ENV

_CONFIGURED_COMMANDS: WeakSet[click.Command] = WeakSet()
_GLOBAL_OPTION_COMMANDS: WeakSet[click.Command] = WeakSet()

#: Set by the JSON boundary; the invoked command records whether it renders its own result.
_JSON_RUN: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "phlo_json_run", default=None
)

#: Attribute marking a command that streams or is interactive, so it has no JSON result.
NO_JSON_ATTRIBUTE = "phlo_no_json"

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

#: Every command accepts both spellings; child contexts inherit them from the root.
HELP_OPTION_NAMES = ("-h", "--help")

#: Exit code for an invocation the user cancelled (Ctrl+C, or No at a prompt).
CANCELLED_EXIT_CODE = 130

#: Options every command takes wherever they appear, listed once in root help.
GLOBAL_OPTION_NAMES = ("--json", "--no-color", "--non-interactive", "--verbose")

#: The line every help page but the root's ends its options with.
GLOBAL_OPTIONS_POINTER = "Global Options: See `phlo --help`"


def disable_color(ctx: click.Context) -> None:
    """Turn colour off for this invocation and for the tools it runs."""
    os.environ["NO_COLOR"] = "1"
    os.environ["CLICOLOR"] = "0"
    current: click.Context | None = ctx
    while current is not None:
        current.color = False
        current = current.parent


def _set_no_color(ctx: click.Context, param: click.Parameter, value: bool) -> None:
    if value:
        disable_color(ctx)


def _chain_no_color(option: click.Parameter) -> None:
    """Make a command's own ``--no-color`` turn colour off everywhere too."""
    own = option.callback

    def callback(ctx: click.Context, param: click.Parameter, value: Any) -> Any:
        _set_no_color(ctx, param, value)
        return own(ctx, param, value) if own is not None else value

    option.callback = callback


def _chain_verbose(option: click.Parameter) -> None:
    """Make a command's own ``--verbose`` show how it goes about its work too."""
    own = option.callback

    def callback(ctx: click.Context, param: click.Parameter, value: Any) -> Any:
        if value:
            _say_everything(ctx)
        return own(ctx, param, value) if own is not None else value

    option.callback = callback


def _say_everything(ctx: click.Context) -> None:
    ctx.meta["phlo_verbose"] = True


class GlobalOption(click.Option):
    """A global option a command takes implicitly; described once, at the root."""


def _add_global_options(command: click.Command) -> None:
    """Let ``command`` take the global options too, unless it hands options on.

    The options are hidden from its own help, which points to root help
    instead. A command that already has one of these options keeps its own.
    """
    if passes_options_through(command) or command in _GLOBAL_OPTION_COMMANDS:
        return
    _GLOBAL_OPTION_COMMANDS.add(command)
    taken = {name for param in command.params for name in (*param.opts, *param.secondary_opts)}
    for param in command.params:
        if "--no-color" in param.opts and not isinstance(param, GlobalOption):
            _chain_no_color(param)
        if "--verbose" in param.opts and not isinstance(param, GlobalOption):
            _chain_verbose(param)
    for name in GLOBAL_OPTION_NAMES:
        if name not in taken:
            command.params.append(
                GlobalOption(
                    [name],
                    is_flag=True,
                    expose_value=False,
                    hidden=True,
                    callback=_set_no_color if name == "--no-color" else _set_mode,
                )
            )
    original = command.format_options

    @functools.wraps(original)
    def format_options(ctx: click.Context, formatter: click.HelpFormatter) -> None:
        if ctx.parent is not None:
            original(ctx, formatter)
            formatter.write_paragraph()
            formatter.write_text(GLOBAL_OPTIONS_POINTER)
            return
        # Every root option works with any command, so root help names them so.
        rows = [row for param in command.get_params(ctx) if (row := param.get_help_record(ctx))]
        if rows:
            with formatter.section("Global Options"):
                formatter.write_dl(rows)
        if isinstance(command, click.Group):
            command.format_commands(ctx, formatter)

    cast(Any, command).format_options = format_options


def _without_markdown_fences(text: str) -> str:
    """Print Markdown code fences in docstrings as plain indented examples.

    Inside a fence, a ``# comment`` line labels the commands below it, so it
    loses its ``#`` and reads as the example's label.
    """
    lines: list[str] = []
    fenced = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if fenced and stripped.startswith("# "):
            line = line[: len(line) - len(line.lstrip())] + stripped[2:]
        lines.append(line)
    return "\n".join(lines)


def passes_options_through(command: click.Command) -> bool:
    """Whether a command hands its options to a wrapped tool (psql, mc, trino, exec)."""
    # Commands that only take UNPROCESSED subcommand arguments (kafka, airbyte,
    # polaris) still reject unknown options and treat -h as their own help.
    return bool(command.context_settings.get("ignore_unknown_options"))


def _set_help_names(command: click.Command) -> None:
    # Wrapped tools own `-h` (`phlo postgres -h HOST` is psql's host), so they
    # answer only to --help; every other command also takes -h.
    names = ["--help"] if passes_options_through(command) else list(HELP_OPTION_NAMES)
    command.context_settings.setdefault("help_option_names", names)


def _keep_indented_blocks(text: str) -> str:
    """Mark indented paragraphs (examples, command listings) so Click keeps their lines.

    Click rewraps every help paragraph, which runs example commands together on
    one line. A paragraph with an indented line is a block of commands or rows,
    so it is printed as written.
    """
    text = _without_markdown_fences(text)
    paragraphs = text.split("\n\n")
    kept = []
    for paragraph in paragraphs:
        lines = paragraph.splitlines()
        if (
            lines
            and lines[0].strip() != "\b"
            and any(line.startswith((" ", "\t")) and line.strip() for line in lines)
        ):
            paragraph = "\b\n" + paragraph
        kept.append(paragraph)
    return "\n\n".join(kept)


def _format_help_text(command: click.Command, original: Any) -> Any:
    @functools.wraps(original)
    def format_help_text(ctx: click.Context, formatter: click.HelpFormatter) -> None:
        saved = command.help
        if saved:
            command.help = _keep_indented_blocks(saved)
        try:
            original(ctx, formatter)
        finally:
            command.help = saved

    return format_help_text


def format_command_rows(
    formatter: click.HelpFormatter, rows: Sequence[tuple[str, str]], heading: str = "Commands"
) -> None:
    """Write command rows with whole first sentences; long ones wrap, never end in '...'."""
    if rows:
        with formatter.section(heading):
            formatter.write_dl(list(rows))


def short_help(command: click.Command) -> str:
    """A command's one-line summary, never cut short with an ellipsis."""
    return command.get_short_help_str(limit=10_000)


def _format_commands(group: click.Group) -> Any:
    def format_commands(ctx: click.Context, formatter: click.HelpFormatter) -> None:
        rows = []
        for name in group.list_commands(ctx):
            command = group.get_command(ctx, name)
            if command is None or command.hidden:
                continue
            rows.append((name, short_help(command)))
        format_command_rows(formatter, rows)

    return format_commands


def _parse_group_args(group: click.Group, original: Any) -> Any:
    @functools.wraps(original)
    def parse_args(ctx: click.Context, args: list[str]) -> list[str]:
        # A group run without a subcommand shows its help and succeeds; Click
        # would print the same help but exit 2 as if it were a usage error.
        # Options alone, such as `phlo --json`, still name no subcommand.
        if group.no_args_is_help and not ctx.resilient_parsing:
            if not args:
                show.raw(ctx.get_help(), color=ctx.color)
                ctx.exit(0)
            rest = original(ctx, args)
            if not ctx._protected_args and not group.invoke_without_command and not group.chain:
                show.raw(ctx.get_help(), color=ctx.color)
                ctx.exit(0)
            return rest
        return original(ctx, args)

    return parse_args


def _json_option(command: click.Command) -> click.Option | None:
    return next(
        (p for p in command.params if isinstance(p, click.Option) and "--json" in p.opts),
        None,
    )


def _requests_json(command: click.Command, args: Sequence[str]) -> bool:
    """Recognize phlo options without mistaking argument values for flags.

    This is an intent check before Click parses (and potentially rejects) the
    invocation. Click remains authoritative for validation. Stop at passthrough
    arguments, so wrapped programs retain ownership of their option vocabulary.
    """
    tokens = list(args)
    options = {
        opt: p
        for p in command.params
        if isinstance(p, click.Option)
        for opt in (*p.opts, *p.secondary_opts)
    }
    positional = [p for p in command.params if isinstance(p, click.Argument)]
    index = 0
    arg_index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "--":
            return False
        name = token.split("=", 1)[0]
        option = options.get(name)
        if token in command.context_settings.get("help_option_names", HELP_OPTION_NAMES) or (
            option is not None and option.is_eager
        ):
            # Eager exits must not resolve trailing command names or providers.
            remaining = tokens[index:]
            if "--" in remaining:
                remaining = remaining[: remaining.index("--")]
            return any(token.split("=", 1)[0] == "--json" for token in remaining)
        if option is not None:
            if name == "--json":
                return True
            index += 1
            if not option.is_flag and "=" not in token:
                index += option.nargs
            continue
        if token.startswith("-"):
            index += 1
            continue
        if isinstance(command, click.Group):
            with click.Context(command) as ctx:
                child = command.get_command(ctx, token)
            if child is None:
                # A misspelled command has no options to consult, so take --json at its word.
                rest = tokens[index + 1 :]
                if "--" in rest:
                    rest = rest[: rest.index("--")]
                return "--json" in rest
            return _requests_json(child, tokens[index + 1 :])
        if arg_index < len(positional):
            argument = positional[arg_index]
            if argument.type == click.UNPROCESSED and passes_options_through(command):
                return False
            if argument.nargs == -1:
                index += 1
                continue
            arg_index += 1
            index += max(argument.nargs, 1)
        else:
            index += 1
    return False


def _set_mode(ctx: click.Context, param: click.Parameter, value: bool) -> None:
    if value:
        ctx.meta[f"phlo_{param.name}"] = True


def refuses_json(reason: str) -> Callable[[click.Command], click.Command]:
    """Mark a command that streams or talks interactively: ``--json`` is refused before it runs.

    Put it above the ``@click.command`` line.
    """

    def mark(command: click.Command) -> click.Command:
        setattr(command, NO_JSON_ATTRIBUTE, reason)
        return command

    return mark


def _json_selected(option: click.Option | None, ctx: click.Context) -> bool:
    """Whether the command's own ``--json`` option was passed (a flag, or a ``flag_value``)."""
    if option is None or not option.name or option.name not in ctx.params:
        return False
    value = ctx.params[option.name]
    if isinstance(option.flag_value, str):
        return value == option.flag_value
    return bool(value)


def _prepare_command(ctx: click.Context, command: click.Command) -> None:
    option = _json_option(command)
    requested = bool(ctx.meta.get("phlo_json"))
    local = _json_selected(option, ctx)
    if local:
        ctx.meta["phlo_json"] = True
    if (requested or local) and not isinstance(command, click.Group):
        reason = getattr(command, NO_JSON_ATTRIBUTE, None)
        if reason:
            raise user_error(
                f"'{ctx.command_path}' has no JSON result: {reason}",
                reason_code="json_not_supported",
                details=["Run without --json."],
            )
        run = _JSON_RUN.get()
        if run is not None and run.get("generic") is None:
            run["generic"] = option is None or isinstance(option, GlobalOption)
            ctx.meta["phlo_json_native"] = not run["generic"]
    if (
        requested
        and not isinstance(command, click.Group)
        and option is not None
        and option.name
        and option.expose_value
    ):
        ctx.params[option.name] = option.flag_value if isinstance(option.flag_value, str) else True


def _configure(command: click.Command) -> None:
    """Adapt package commands without replacing custom Click classes or parsers."""
    if isinstance(command, click.Group):
        for child in command.commands.values():
            _configure(child)
    if isinstance(command, (PhloCommand, PhloGroup)) or command in _CONFIGURED_COMMANDS:
        return
    _add_global_options(command)
    original = command.invoke
    target = cast(Any, command)
    _set_help_names(command)
    target.format_help_text = _format_help_text(command, command.format_help_text)
    if isinstance(command, click.Group):
        if type(command).format_commands is click.Group.format_commands:
            target.format_commands = _format_commands(command)
        target.parse_args = _parse_group_args(command, command.parse_args)

    @functools.wraps(original)
    def invoke(ctx: click.Context) -> Any:
        _prepare_command(ctx, command)
        return original(ctx)

    # Preserve callback identity and its decorator chain for package consumers
    # which call the callback directly; policy belongs to Click invocation.
    cast(Any, command).invoke = invoke
    _CONFIGURED_COMMANDS.add(command)


@contextlib.contextmanager
def _captured_streams() -> Generator[tuple[Any, Any]]:
    """Capture stdout and stderr, including what child processes write to them.

    Python-level writes and child writes share one file per stream, so they keep
    their order. Yields the two files; read them after the block.
    """
    with tempfile.TemporaryFile(mode="w+b") as out, tempfile.TemporaryFile(mode="w+b") as err:
        yield from _redirected(out, err)


def _redirected(out: Any, err: Any) -> Generator[tuple[Any, Any]]:
    saved_streams = (sys.stdout, sys.stderr)
    for stream in saved_streams:
        with contextlib.suppress(Exception):
            stream.flush()
    saved_fds = [os.dup(1), os.dup(2)]
    try:
        os.dup2(out.fileno(), 1)
        os.dup2(err.fileno(), 2)
        # reason: the streams must outlive this block (loggers keep them), so no `with`
        sys.stdout = open(1, "w", encoding="utf-8", closefd=False, buffering=1)  # noqa: SIM115
        # reason: same as stdout above
        sys.stderr = open(2, "w", encoding="utf-8", closefd=False, buffering=1)  # noqa: SIM115
        yield out, err
    finally:
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(Exception):
                # Left open: a logging handler may still hold the stream, and it
                # writes to fd 1 or 2, which the lines below point back at the terminal.
                stream.flush()
        sys.stdout, sys.stderr = saved_streams
        os.dup2(saved_fds[0], 1)
        os.dup2(saved_fds[1], 2)
        for fd in saved_fds:
            os.close(fd)


def _errors_in(data: Any, label: str = "", depth: int = 0) -> list[str]:
    """The failure messages a result carries in ``error`` or ``errors`` fields, nested or not.

    A message found under a named part of the result (a backend, a schema) is
    prefixed with that name.
    """
    if not isinstance(data, dict) or depth > 3:
        return []
    prefix = f"{label}: " if label else ""
    found: list[str] = []
    error = data.get("error")
    if isinstance(error, str) and error:
        found.append(prefix + error)
    errors = data.get("errors")
    if isinstance(errors, list):
        found.extend(
            prefix
            + (item if isinstance(item, str) else json.dumps(item, sort_keys=True, default=str))
            for item in errors
            if item
        )
    for key, value in data.items():
        if key in {"error", "errors"}:
            continue
        if isinstance(value, dict):
            found.extend(_errors_in(value, str(key), depth + 1))
        elif isinstance(value, list):
            for item in value:
                name = (
                    str(item.get("schema") or item.get("name") or key)
                    if isinstance(item, dict)
                    else str(key)
                )
                found.extend(_errors_in(item, name, depth + 1))
    return found


def _split_trailing_json(content: str) -> tuple[str, list[str]]:
    """Split a run's output into what a wrapped tool printed and the result it ended with.

    A command that runs ``docker compose`` prints that tool's output before its
    own result. The result is the JSON document at the end; the lines before it
    are chatter, returned to be reported as warnings. Output that is not
    ``text`` followed by a JSON document comes back unchanged.
    """
    try:
        json.loads(content)
    except ValueError:
        pass
    else:
        return content, []
    for match in re.finditer(r"^[{\[]", content, re.MULTILINE):
        try:
            json.loads(content[match.start() :])
        except ValueError:
            continue
        before = content[: match.start()]
        return content[match.start() :], [
            line.strip() for line in before.splitlines() if line.strip()
        ]
    return content, []


def _is_envelope(text: str) -> bool:
    with contextlib.suppress(ValueError):
        found = json.loads(text)
        return isinstance(found, dict) and {"data", "warnings", "errors"} <= found.keys()
    return False


def _read_captured(handle: Any) -> str:
    handle.seek(0)
    return _ANSI.sub("", handle.read().decode("utf-8", errors="replace"))


def _show_in_phlos_look(exc: click.ClickException) -> None:
    """Have click print this error as phlo prints every result."""
    if not isinstance(exc, click.exceptions.NoArgsIsHelpError):
        cast(Any, exc).show = functools.partial(show.failure, exc)


class _InvocationBoundary(click.Command):
    """Own machine serialization once, at the outermost invoked command."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _set_help_names(self)

    def make_context(self, *args: Any, **kwargs: Any) -> click.Context:
        try:
            return super().make_context(*args, **kwargs)
        except click.ClickException as exc:
            _show_in_phlos_look(exc)
            raise

    def invoke(self, ctx: click.Context) -> Any:
        try:
            return self._invoke(ctx)
        except click.ClickException as exc:
            _show_in_phlos_look(exc)
            raise

    def _invoke(self, ctx: click.Context) -> Any:
        try:
            return super().invoke(ctx)
        except MissingSecretError as exc:
            # A project that was never initialised, or lost a credential: say how to fix it.
            raise user_error(
                f"{exc.name} is not set",
                details=[f"Set it with `phlo secrets set {exc.name}`, or in the environment."],
                run="phlo services init",
                reason_code="missing_secret",
            ) from exc
        except (click.Abort, KeyboardInterrupt, EOFError):
            # Cancelling is not a failure: say so plainly and exit 130 like other
            # programs stopped by Ctrl+C. Machine output reports it in its envelope.
            if ctx.meta.get("phlo_json") or ctx.parent is not None:
                raise
            show.line("Cancelled.", err=True)
            ctx.exit(CANCELLED_EXIT_CODE)
        except Exception as exc:
            if ctx.parent is None and (said := unreachable(exc)) is not None:
                raise said from exc
            raise

    def _execute_json(self, args, prog_name, complete_var, extra):
        from phlo.config.project import ProjectConfigError
        from phlo.config.project_secrets import ProjectSecretsError
        from phlo.exceptions import PhloError

        error = None
        exit_code = 0
        run: dict[str, Any] = {"generic": None}
        token = _JSON_RUN.set(run)
        # Only for this run, not for the ones it starts.
        said_live = os.dup(2) if os.environ.pop(JSON_LINES_ENV, None) == "1" else None
        try:
            with _captured_streams() as (out, err):
                try:
                    if not _requests_json(self, args):
                        return None
                    # Discovery is not command output, even if an extension prints
                    # while importing. Capture intent resolution inside this boundary.
                    out.seek(0)
                    out.truncate()
                    err.seek(0)
                    err.truncate()
                    if said_live is not None:
                        os.dup2(said_live, 2)
                    result = super().main(
                        args=args,
                        prog_name=prog_name,
                        complete_var=complete_var,
                        standalone_mode=False,
                        **extra,
                    )
                    if isinstance(result, int):
                        exit_code = result
                except click.ClickException as exc:
                    error = exc
                    exit_code = exc.exit_code
                except (click.Abort, KeyboardInterrupt, EOFError):
                    error = user_error(
                        "Cancelled. Nothing more was changed.", reason_code="cancelled"
                    )
                    exit_code = CANCELLED_EXIT_CODE
                except SystemExit as exc:
                    exit_code = exc.code if isinstance(exc.code, int) else 1
                except (PhloError, ProjectConfigError, ProjectSecretsError) as exc:
                    # Says what is wrong and what to do, as it does without --json.
                    error = user_error(str(exc), reason_code=type(exc).__name__)
                    exit_code = 1
                except Exception as exc:
                    logging.getLogger(__name__).error(
                        "cli_unexpected_failure", extra={"error_type": type(exc).__name__}
                    )
                    error = user_error(
                        "Unexpected command failure",
                        reason_code="internal_error",
                        run="phlo doctor",
                    )
                    exit_code = 1
                for stream in (sys.stdout, sys.stderr):
                    with contextlib.suppress(Exception):
                        stream.flush()
                content = _read_captured(out).strip()
                chatter = _read_captured(err)
                if said_live is not None:
                    # Said for whoever follows the work, so it is no warning.
                    content, before = _split_trailing_json(content)
                    os.write(said_live, "".join(f"{line}\n" for line in before).encode())
        finally:
            _JSON_RUN.reset(token)
            if said_live is not None:
                os.close(said_live)
        warnings = [line.strip() for line in chatter.splitlines() if line.strip()]
        return content, error, exit_code, warnings, bool(run["generic"])

    @staticmethod
    def _build_json_payload(args, content, error, exit_code, warnings=(), generic=False):
        if error is not None:
            return json.loads(
                json_envelope(
                    warnings=warnings,
                    errors=[error.format_message()],
                    reason_code=getattr(
                        error,
                        "reason_code",
                        "invalid_arguments" if exit_code == 2 else "operation_failed",
                    ),
                    status="cancelled"
                    if getattr(error, "reason_code", None) == "cancelled"
                    else "error",
                    next_steps=getattr(error, "next_steps", []),
                )
            ), exit_code

        if exit_code and not content.strip() and warnings and _is_envelope(warnings[-1]):
            # Another phlo did the work, and said on stderr why it failed.
            *warnings, content = warnings
        content, preamble = _split_trailing_json(content)
        warnings = [*warnings, *preamble]
        try:
            data = json.loads(content)
        except ValueError:
            # Help asked for, or shown by a group run without a subcommand.
            shown_help = exit_code == 0 and content.startswith("Usage:")
            if shown_help or any(token in args for token in (*HELP_OPTION_NAMES, "--version")):
                return json.loads(json_envelope(data={"help": content}, warnings=warnings)), (
                    exit_code
                )
            if generic and not exit_code:
                return json.loads(
                    json_envelope(data={"output": content}, warnings=warnings)
                ), exit_code
            # A command that reported its failure on stderr and exited: that line is the error.
            reported = list(warnings[-1:]) if exit_code and warnings else []
            warnings = list(warnings[: len(warnings) - len(reported)])
            if generic:
                reported = reported or [content or "Command failed"]
            elif exit_code and not reported and content.strip():
                # A native command that printed its failure instead of raising one.
                reported = [content.strip().splitlines()[-1].strip()]
            payload = json.loads(
                json_envelope(
                    warnings=warnings,
                    errors=reported
                    or ["Command failed" if exit_code else "Command did not produce a JSON result"],
                    reason_code="operation_failed" if exit_code else "invalid_json_output",
                )
            )
            return payload, exit_code or 1

        if isinstance(data, dict) and {"data", "warnings", "errors"} <= data.keys():
            payload = data
            payload["warnings"] = [*payload["warnings"], *warnings]
            payload.setdefault("schema_version", 1)
            payload.setdefault("status", "error" if exit_code or data["errors"] else "success")
            payload.setdefault("reason_code", None)
            payload.setdefault("next_steps", [])
        else:
            payload = json.loads(
                json_envelope(
                    data=data, warnings=warnings, status="error" if exit_code else "success"
                )
            )
        if exit_code and payload["status"] == "success":
            payload["status"] = "error"
        if exit_code and not payload["errors"]:
            # A native result followed by a failing exit: the result's own error text,
            # else the last thing the command said on stderr, else how it ended.
            reasons = _errors_in(payload["data"])
            if reasons:
                payload["errors"] = reasons
            elif payload["warnings"]:
                payload["errors"] = [payload["warnings"][-1]]
                payload["warnings"] = payload["warnings"][:-1]
            else:
                payload["errors"] = [f"Command exited with code {exit_code}"]
        if payload["status"] in {"error", "partial", "cancelled"} or payload["errors"]:
            exit_code = exit_code or 1
        if exit_code and not payload.get("reason_code"):
            payload["reason_code"] = "operation_failed"
        return payload, exit_code

    def main(self, args=None, prog_name=None, complete_var=None, standalone_mode=True, **extra):
        args = list(sys.argv[1:] if args is None else args)
        execution = (
            self._execute_json(args, prog_name, complete_var, extra)
            if any(token.split("=", 1)[0] == "--json" for token in args)
            else None
        )
        if execution is None:
            return super().main(
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=standalone_mode,
                **extra,
            )
        content, error, exit_code, warnings, generic = execution
        payload, exit_code = self._build_json_payload(
            args, content, error, exit_code, warnings, generic
        )
        payload["exit_code"] = exit_code
        if exit_code and not payload.get("data"):
            # A failure with no result: stdout stays empty and the error
            # document is the one line on stderr. Results that carry per-item
            # failures (data set) stay on stdout.
            show.raw(json.dumps(payload, sort_keys=True), err=True)
        else:
            show.raw(json.dumps(payload, indent=2, sort_keys=True))
        if standalone_mode:
            raise SystemExit(exit_code)
        if exit_code:
            raise click.exceptions.Exit(exit_code)
        return payload


class PhloCommand(_InvocationBoundary):
    """A command with structured failures when its --json option is selected."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _add_global_options(self)

    def invoke(self, ctx: click.Context) -> Any:
        _prepare_command(ctx, self)
        return super().invoke(ctx)

    def format_help_text(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        _format_help_text(self, super().format_help_text)(ctx, formatter)


class PhloGroup(_InvocationBoundary, click.Group):
    """A group with inherited output/interaction policy for installed commands."""

    command_class = PhloCommand
    group_class = type

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.params.extend(
            [
                click.Option(
                    ["--json"],
                    is_flag=True,
                    expose_value=False,
                    callback=_set_mode,
                    help="Return a structured result.",
                ),
                click.Option(
                    ["--non-interactive"],
                    is_flag=True,
                    expose_value=False,
                    callback=_set_mode,
                    help="Never prompt; fail when an action needs confirmation.",
                ),
                click.Option(
                    ["--verbose"],
                    is_flag=True,
                    expose_value=False,
                    callback=_set_mode,
                    help="Say how a command goes about its work, and not only the result.",
                ),
            ]
        )
        _add_global_options(self)

    def add_command(self, cmd: click.Command, name: str | None = None) -> None:
        _configure(cmd)
        super().add_command(cmd, name)

    def format_help_text(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        _format_help_text(self, super().format_help_text)(ctx, formatter)

    def format_commands(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        _format_commands(self)(ctx, formatter)

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        return _parse_group_args(self, super().parse_args)(ctx, args)

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        command = super().get_command(ctx, cmd_name)
        if command is not None:
            # Core and plugin groups may populate children after registration.
            _configure(command)
        return command
