"""Commands that start runs from a terminal: none may begin while a deploy changes the code."""

from __future__ import annotations

import functools
import sys
from typing import TYPE_CHECKING

from phlo.cli.launcher_link import was_forwarded

if TYPE_CHECKING:
    from collections.abc import Callable


def starts_runs[**P, T](command: Callable[P, T]) -> Callable[P, T]:
    """Refuse the command during a deploy, and let a deploy wait until it ends.

    A preview (``--dry-run``) starts nothing, and a command forwarded into a
    container is covered by the one that forwarded it.
    """

    @functools.wraps(command)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        if kwargs.get("dry_run") or was_forwarded():
            return command(*args, **kwargs)
        from phlo.config.env import resolve_project_root
        from phlo.deploy.hold import starting_runs

        with starting_runs(resolve_project_root(None), " ".join(["phlo", *sys.argv[1:]])):
            return command(*args, **kwargs)

    return wrapper
