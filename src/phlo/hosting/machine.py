"""What is where on the machine, and the scripts it has before it has the project.

The machine needs git, uv and a Python; phlo comes with the project, as its lock file says.
Only the disk at :data:`DATA` stays when the machine sleeps, so the project, its Python
packages and the home folder with the keys are all there.
"""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.capabilities.hosts import BootFiles
from phlo.config.network import HOSTED_VARIABLE

if TYPE_CHECKING:
    from collections.abc import Sequence

DATA = "/data"
PROJECT = f"{DATA}/project"
# Gone after a sleep: a file for each command that is running, by its process id.
RUNNING = "/run/phlo"
SESSIONS = f"{RUNNING}/sessions"
# There while the services run and commands may count on them.
AWAKE = f"{RUNNING}/awake"
SCRIPTS = "/phlo"
# Who sent a command, for the records of what was deployed.
ASKED_BY = "PHLO_ASKED_BY"
# In the project's folder on the machine: this is where the project runs.
MARK = Path(".phlo") / "host" / "this-is-the-host"

_VARIABLE = re.compile(r"[A-Z][A-Z0-9_]*")

_SETTINGS = f"""\
export HOME={DATA}/home
export PATH="{PROJECT}/.venv/bin:$HOME/.local/bin:$PATH"
export UV_CACHE_DIR={DATA}/cache/uv UV_PYTHON_INSTALL_DIR={DATA}/python
export {HOSTED_VARIABLE}=1
mkdir -p "$HOME" {SESSIONS}
"""

# Waits for the first version, and ends when nobody has sent one for a quarter of an hour.
_START = f"""\
set -eu
. {SCRIPTS}/settings.sh
quiet=0
while [ ! -e {PROJECT}/{MARK.as_posix()} ]; do
  sleep 2
  quiet=$((quiet + 2))
  for file in {SESSIONS}/*; do
    if [ -d "/proc/${{file##*/}}" ]; then quiet=0; else rm -f "$file"; fi
  done
  if [ "$quiet" -ge 900 ]; then exit 0; fi
done
cd {PROJECT}
exec .venv/bin/python -m phlo.hosting.keeper
"""

# A command from outside. Its text is encoded, so that nothing on the way reads its quotes.
_RUN = f"""\
. {SCRIPTS}/settings.sh
@forget@
echo $$ > {SESSIONS}/$$
cd {PROJECT} 2>/dev/null || cd {DATA}
exec sh -c "$(printf %s "$1" | base64 -d)"
"""


def boot_files(private: Sequence[str]) -> BootFiles:
    """The scripts. Commands from outside do not see the ``private`` variables."""
    if wrong := [name for name in private if not _VARIABLE.fullmatch(name)]:
        raise ValueError(f"not the name of a variable: {wrong[0]}")
    forget = f"unset {' '.join(private)}" if private else ":"
    return BootFiles(
        files={
            f"{SCRIPTS}/settings.sh": _SETTINGS,
            f"{SCRIPTS}/start.sh": _START,
            f"{SCRIPTS}/run.sh": _RUN.replace("@forget@", forget),
        },
        command=("sh", f"{SCRIPTS}/start.sh"),
        disk=DATA,
    )


def as_command(text: str) -> str:
    """What to ask the machine to run so that ``text`` runs in the project's folder."""
    return f"sh {SCRIPTS}/run.sh {base64.b64encode(text.encode()).decode()}"


def on_host(root: Path) -> bool:
    """Whether this folder is the one that runs, on the machine of ``phlo host add``."""
    return (root / MARK).is_file()


__all__ = [
    "ASKED_BY",
    "AWAKE",
    "DATA",
    "MARK",
    "PROJECT",
    "RUNNING",
    "SESSIONS",
    "as_command",
    "boot_files",
    "on_host",
]
