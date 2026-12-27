"""Runs Ollama as the ``ollama`` service of a project, without a container."""

from __future__ import annotations

import os
import sys

from phlo.capabilities.model_servers import ModelServerError

from phlo_core.ollama import program


def main() -> None:
    """Become Ollama. A copy of the project on another computer gets the program first."""
    try:
        found = program.get(lambda text: print(text, flush=True))
    except ModelServerError as exc:
        sys.exit(str(exc))
    os.execv(found, [str(found), "serve"])


if __name__ == "__main__":
    main()
