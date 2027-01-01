"""The ``phlo`` command: the project's own phlo, when uv installed this one as a tool.

``uv tool install "phlo[puddle]"`` puts one phlo on PATH for every project, but a
project's packages (its orchestrator, its tools, the plugins that a person adds) are in
the project's ``.venv``. So inside a project this one starts that one in its place, as
the downloadable program does (``standalone/main.go``). ``phlo init`` stays here, since
the project that it makes has no phlo yet.

Only imports the standard library until it knows which phlo runs, so that handing over
costs next to nothing.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NoReturn

# uv writes this into the environment of each tool that it installs, and nowhere else.
_TOOL_MARK = "uv-receipt.toml"
_NAMES_PHLO = re.compile(r"\s*phlo\s*(?![\w.-])", re.IGNORECASE)
_ASKS_ONLY = {"--help", "-h", "--version"}


def main() -> None:
    """Run the project's phlo if this one is a uv tool inside a project, or else this one."""
    if (Path(sys.prefix) / _TOOL_MARK).is_file():
        _hand_over(sys.argv[1:])
    from phlo.cli.main import main as run

    run()


def _hand_over(args: Sequence[str]) -> None:
    """Become the project's phlo. Returns when this one is to run after all."""
    # An upgrade is driven by the release that it installs, from outside the project. A project
    # that is to follow the releases can have a phlo from before `--released`.
    if _command(args) == "init" or not {"--relaunched", "--released"}.isdisjoint(args):
        return
    root = _project()
    if root is None or not _depends_on_phlo(root / "pyproject.toml"):
        return
    phlo = _phlo_of(root)
    if phlo is None:
        if _only_asks(args) or "_PHLO_COMPLETE" in os.environ:
            return
        _install(root)
        phlo = _phlo_of(root)
    if phlo is None:
        _stop("uv put no phlo in this project's .venv. Try the same command with `uv run phlo`.")
    _become(phlo, args)


def _only_asks(args: Sequence[str]) -> bool:
    return not args or _command(args) == "help" or not _ASKS_ONLY.isdisjoint(args)


def _command(args: Sequence[str]) -> str | None:
    return next((arg for arg in args if not arg.startswith("-")), None)


def _project() -> Path | None:
    try:
        here = Path.cwd()
    except FileNotFoundError:
        return None
    return next((at for at in (here, *here.parents) if (at / "phlo.yaml").is_file()), None)


def _depends_on_phlo(pyproject: Path) -> bool:
    """Whether uv would install phlo for this project."""
    try:
        project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
    except (OSError, ValueError):
        return False
    needs = project.get("dependencies", []) if isinstance(project, dict) else []
    return any(isinstance(need, str) and _NAMES_PHLO.match(need) for need in needs)


def _phlo_of(root: Path) -> Path | None:
    windows = sys.platform == "win32"
    programs = root / ".venv" / ("Scripts" if windows else "bin")
    end = ".exe" if windows else ""
    phlo = programs / f"phlo{end}"
    # Its Python is a link, whose target can be gone.
    return phlo if phlo.is_file() and (programs / f"python{end}").exists() else None


def _install(root: Path) -> None:
    uv = shutil.which("uv")
    if uv is None:
        _stop("this project's packages are not installed, and that needs uv on PATH.")
    print("Installing this project's packages into .venv with uv", file=sys.stderr, flush=True)
    env = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"}
    # The command's own output stays clean, for `--json` and for pipes.
    code = subprocess.call([uv, "sync"], cwd=root, env=env, stdout=sys.stderr.fileno())
    if code:
        _stop("uv could not install this project's packages.", code)


def _become(phlo: Path, args: Sequence[str]) -> NoReturn:
    env = _environment(phlo)
    if sys.platform == "win32":
        # Windows has no exec: the shell would not wait for the new process.
        process = subprocess.Popen([str(phlo), *args], env=env)
        while True:
            try:
                raise SystemExit(process.wait())
            except KeyboardInterrupt:
                continue  # The other one hears it too, and ends in its own way.
    try:
        os.execve(phlo, [str(phlo), *args], env)
    except OSError as exc:
        _stop(f"cannot run {phlo}: {exc.strerror}. Delete the folder .venv and try again.")


def _environment(phlo: Path) -> Mapping[str, str]:
    """What activating the project's environment would set."""
    path = os.environ.get("PATH", os.defpath)
    return {
        **os.environ,
        "PATH": f"{phlo.parent}{os.pathsep}{path}",
        "VIRTUAL_ENV": str(phlo.parent.parent),
    }


def _stop(why: str, code: int = 1) -> NoReturn:
    print(f"phlo: {why}", file=sys.stderr)
    raise SystemExit(code)
