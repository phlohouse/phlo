"""Build phlo-observatory: put the built web server into every wheel.

A project without containers runs Observatory from its wheel. A release builds the server
first (``make observatory-server``). A phlo installed from GitHub has only the web sources,
so the server is built here, with the Node.js that ``build_backend.py`` asks for. When that
fails the install fails, because uv keeps the wheel it builds: one without a server would
stay broken after the reason, such as a lost connection, is gone.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

# setuptools does not put this folder on the path by itself.
sys.path.insert(0, str(Path(__file__).parent))

from build_backend import PACKAGE, SERVER

_NOT_SOURCES = shutil.ignore_patterns("node_modules", ".output", ".nitro", ".tanstack")


def _node() -> tuple[Path, Path]:
    """The Node.js program of the build requirement, and its npm."""
    import nodejs_wheel

    root = Path(nodejs_wheel.__file__).parent
    if os.name == "nt":
        return root / "node.exe", root / "node_modules" / "npm" / "bin" / "npm-cli.js"
    return root / "bin" / "node", root / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js"


def build_server(out: Path) -> None:
    """Build the web server from the sources into ``out``, leaving the sources as they are."""
    node, npm = _node()
    # npm's own scripts call plain `node`.
    environment = {**os.environ, "PATH": f"{node.parent}{os.pathsep}{os.environ.get('PATH', '')}"}
    with tempfile.TemporaryDirectory(prefix="phlo-observatory-") as folder:
        sources = Path(folder) / "web"
        shutil.copytree(PACKAGE, sources, ignore=_NOT_SOURCES)
        for command in (
            [str(npm), "ci", "--no-audit", "--no-fund"],
            [str(npm), "run", "build"],
            [str(sources / "scripts" / "third-party-licenses.mjs")],
        ):
            subprocess.run([str(node), *command], cwd=sources, env=environment, check=True)
        shutil.copytree(sources / ".output", out, dirs_exist_ok=True)


class BuildWithServer(build_py):
    """Add the built web server to the package when the sources come without one."""

    def run(self) -> None:
        """Build the package, then the server if this wheel still lacks it."""
        super().run()
        if self.editable_mode or (PACKAGE / SERVER).is_file():
            return
        build_server(Path(self.build_lib) / "phlo_observatory" / ".output")


setup(cmdclass={"build_py": BuildWithServer})
