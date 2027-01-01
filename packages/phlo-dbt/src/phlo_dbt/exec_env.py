"""Run dbt with the environment variables its generated profile refers to.

A generated profile keeps credentials out of the file: it refers to them with
``env_var()``, and the process that generates the profile sets them before it
starts dbt. ``phlo dbt`` and the services compile hook run dbt in the
orchestrator container through ``exec``, a new process that inherits none of
them, so they start dbt through this module. It resolves the profile inside the
container, as the orchestrator does when it loads definitions, which sets the
variables, and then replaces itself with the dbt command::

    python -m phlo_dbt.exec_env --project-dir /app/dbt --target dev -- dbt compile
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from phlo_dbt.model_answers import dbt_command

MODULE = "phlo_dbt.exec_env"


def exec_command(
    dbt_command: Sequence[str], *, project_dir: str | None = None, target: str | None = None
) -> list[str]:
    """Return ``dbt_command`` wrapped so it runs with its profile's variables set."""
    wrapper = ["python", "-m", MODULE]
    if project_dir is not None:
        wrapper.extend(["--project-dir", project_dir])
    if target is not None:
        wrapper.extend(["--target", target])
    return [*wrapper, "--", *dbt_command]


def prepare_profile_env(*, project_dir: Path | None, target: str | None) -> None:
    """Set the variables the generated profile refers to, in this process."""
    from phlo.application.discovery import discover_capabilities

    from phlo_dbt.runtime_config import resolve_dbt_runtime_config

    discover_capabilities()
    resolve_dbt_runtime_config(None, target=target, project_dir=project_dir)


def main(argv: Sequence[str] | None = None) -> None:
    """Parse ``[--project-dir DIR] [--target NAME] -- COMMAND...`` and exec COMMAND."""
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}")
    parser.add_argument("--project-dir")
    parser.add_argument("--target")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = list(args.command)
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        parser.error("no command to run")
    prepare_profile_env(
        project_dir=Path(args.project_dir) if args.project_dir else None, target=args.target
    )
    # ast-grep-ignore: no-tool-name-check, reason: the command that is run
    if command[0] == "dbt" and args.project_dir:
        command[:1] = dbt_command(command[0], Path(args.project_dir))
    sys.stdout.flush()
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
