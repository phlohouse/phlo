"""The Observatory web server as an ordinary process, for a stack without containers.

``python -m phlo_observatory.native`` is the ``observatory`` service's native command.
Published packages carry the built server, and Node.js comes from the
``phlo-observatory[native]`` extra. A source checkout has the web sources instead: once
their packages are installed (``npm ci``), the development server runs from them.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from pathlib import Path

SOURCE = Path(__file__).parent
SERVER = SOURCE / ".output" / "server" / "index.mjs"
_VITE = SOURCE / "node_modules" / "vite" / "bin" / "vite.js"


class NativeObservatoryError(RuntimeError):
    """The web server could not be started as a process on this machine."""


def node() -> str:
    """The Node.js to run: the extra's, else the machine's own."""
    spec = importlib.util.find_spec("nodejs_wheel")
    for root in (spec.submodule_search_locations or ()) if spec else ():
        path = Path(root) / "bin" / "node"
        if path.is_file():
            return str(path)
    if found := shutil.which("node"):
        return found
    raise NativeObservatoryError(
        "Node.js is not installed; add it with: uv add 'phlo-observatory[native]'"
    )


def command(host: str, port: str) -> list[str]:
    """How to serve Observatory from what this package holds."""
    if SERVER.is_file():
        return [node(), str(SERVER)]
    if _VITE.is_file():
        return [node(), str(_VITE), "dev", "--host", host, "--port", port]
    raise NativeObservatoryError(
        "This copy of phlo-observatory has no built web server. In a phlo checkout, build it "
        "with: make observatory-server"
    )


def main() -> None:
    """Become the web server."""
    host, port = os.environ.get("HOST", "127.0.0.1"), os.environ.get("PORT", "3001")
    try:
        arguments = command(host, port)
    except NativeObservatoryError as exc:
        sys.exit(str(exc))
    os.chdir(SOURCE)
    # The browser's server only talks to the API, so it gets none of the project's secrets.
    environment = {
        name: value
        for name, value in os.environ.items()
        if name in {"PATH", "HOME", "TZ", "HOST", "PORT", "PHLO_API_URL", "NODE_EXTRA_CA_CERTS"}
    }
    environment["NODE_ENV"] = "production" if SERVER.is_file() else "development"
    os.execve(arguments[0], arguments, environment)


if __name__ == "__main__":
    main()
