"""How the shell of a terminal starts: as its person knows it, in the project's environment.

``phlo`` and the project's other programs are in a virtual environment. Someone's
own startup files can put other folders before it on the path, so it is activated
after them. Each shell has its own way to run one more file at the end. Nothing
of the person's own files is changed.
"""

from __future__ import annotations

import os
import pwd
import shlex
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

# Of the terminal window phlo was started from. This is another one.
_OF_ANOTHER_WINDOW = ("TERM_PROGRAM", "TERM_PROGRAM_VERSION", "TERM_SESSION_ID")


@dataclass(frozen=True, slots=True)
class Start:
    """What to run, and what it finds in its environment."""

    program: str
    arguments: list[str]
    environment: dict[str, str] = field(default_factory=dict)


def shell_of_person() -> str:
    """The shell of the person who started phlo."""
    chosen = os.environ.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell
    return chosen if chosen and os.access(chosen, os.X_OK) else "/bin/sh"


def environment_folder(root: Path) -> Path | None:
    """The project's virtual environment, or the one phlo runs in, or None without either."""
    candidates = [root / ".venv"]
    if sys.prefix != sys.base_prefix:
        candidates.append(Path(sys.prefix))
    return next((one for one in candidates if (one / "bin" / "activate").is_file()), None)


def how_to_start(root: Path, folder: Path, environment: Mapping[str, str]) -> Start:
    """The person's login shell, with the project's environment active once it is ready.

    ``folder`` is for the startup files of this one shell.
    """
    shell = shell_of_person()
    name = Path(shell).name
    kept = {key: value for key, value in environment.items() if key not in _OF_ANOTHER_WINDOW}
    login = Start(shell, [f"-{name}"], kept)
    venv = environment_folder(root)
    if venv is None:
        return login
    activate = f". {shlex.quote(str(venv / 'bin' / 'activate'))}\n"
    if name == "zsh":
        return _zsh(login, folder, activate)
    if name == "bash":
        file = _write(folder / "bashrc", _BASH + activate)
        return Start(shell, ["bash", "--rcfile", str(file), "-i"], kept)
    if name == "fish":
        fish = venv / "bin" / "activate.fish"
        if not fish.is_file():
            return login
        # In fish, only a backslash and a quote mean something between single quotes.
        path = str(fish).replace("\\", "\\\\").replace("'", "\\'")
        return Start(shell, ["-fish", "--init-command", f"source '{path}'"], kept)
    if name in {"sh", "dash", "ksh", "mksh"}:
        # Read by an interactive shell after the files of a login.
        own = kept.get("ENV")
        before = f"[ -r {shlex.quote(own)} ] && . {shlex.quote(own)}\n" if own else ""
        file = _write(folder / "shrc", before + activate)
        return Start(shell, login.arguments, {**kept, "ENV": str(file)})
    return login


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


# A login shell takes no file of ours, so this does what a login shell does.
_BASH = """[ -r /etc/profile ] && . /etc/profile
for phlo_file in ~/.bash_profile ~/.bash_login ~/.profile; do
  if [ -r "$phlo_file" ]; then . "$phlo_file"; break; fi
done
unset phlo_file
"""

# zsh reads its files from ZDOTDIR. Each of ours reads the person's own one of that name,
# with their ZDOTDIR in place meanwhile, because their files may use it or change it.
_ZSH = """PHLO_ZDOTDIR=${{ZDOTDIR-}}
if [[ -n ${{PHLO_OWN_ZDOTDIR-}} ]]; then ZDOTDIR=$PHLO_OWN_ZDOTDIR; else unset ZDOTDIR; fi
{before}[[ -r ${{ZDOTDIR:-$HOME}}/{name} ]] && . "${{ZDOTDIR:-$HOME}}/{name}"
"""
_ZSH_NEXT = """PHLO_OWN_ZDOTDIR=${ZDOTDIR-}
ZDOTDIR=$PHLO_ZDOTDIR
"""
# macOS chooses the history file by ZDOTDIR, before anyone's own files.
_ZSH_HISTORY = """[[ ${HISTFILE-} == $PHLO_ZDOTDIR/* ]] && HISTFILE=${ZDOTDIR:-$HOME}/${HISTFILE:t}
"""


def _zsh(login: Start, folder: Path, activate: str) -> Start:
    for name in (".zshenv", ".zprofile", ".zshrc"):
        before = _ZSH_HISTORY if name == ".zshrc" else ""
        _write(folder / name, _ZSH.format(name=name, before=before) + _ZSH_NEXT)
    last = _ZSH.format(name=".zlogin", before="") + "unset PHLO_ZDOTDIR PHLO_OWN_ZDOTDIR\n"
    _write(folder / ".zlogin", last + activate)
    own = {"PHLO_OWN_ZDOTDIR": login.environment.get("ZDOTDIR", ""), "ZDOTDIR": str(folder)}
    return Start(login.program, login.arguments, {**login.environment, **own})
