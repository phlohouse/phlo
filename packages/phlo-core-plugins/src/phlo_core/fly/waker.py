"""The small machine's program: start the project's machine when its time has come.

Fly.io starts it about once an hour. It reads when the project wants to be woken, waits when
that is soon, and ends. A machine that should be awake and is not is started right away.
"""

from __future__ import annotations

import os
import sys
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from phlo_core.fly.api import TOKEN_VARIABLE, App, FlyError, wake_time

if TYPE_CHECKING:
    from collections.abc import Callable

# Fly.io promises "about" an hour between two starts.
SOON = timedelta(minutes=90)
_AGAIN_SECONDS = 60.0
# Until Fly.io starts this program again.
_TRIES = 50


def _now() -> datetime:
    return datetime.now(UTC)


def wake_when_due(
    app: App,
    *,
    now: Callable[[], datetime] = _now,
    pause: Callable[[float], None] = time.sleep,
    say: Callable[[str], None] = print,
) -> bool:
    """Start the machine if it is due within :data:`SOON`; False when that did not work."""
    failed = 0
    while failed < _TRIES:
        try:
            machine = app.project_machine()
            due = wake_time(machine) if machine else None
            if machine is None or due is None or due - now() > SOON:
                say(f"Nothing to start{f' before {due:%Y-%m-%d %H:%M} UTC' if due else ''}")
                return True
            left = (due - now()).total_seconds()
            if left > 0:
                # Looks again now and then: someone may have woken it, and the time be another.
                pause(min(left, _AGAIN_SECONDS))
                continue
            if machine["state"] in {"started", "starting", "created"}:
                say("The project is awake")
                return True
            app.start(machine["id"])
            say(f"Started the project for {due:%Y-%m-%d %H:%M} UTC")
            return True
        except FlyError as exc:
            # A machine that is still stopping is refused, and so is one that finds no room.
            failed += 1
            say(f"Not started yet: {exc}")
            pause(_AGAIN_SECONDS)
    return False


def main() -> int:
    """Wake the app that this machine is part of."""
    app = App(os.environ["FLY_APP_NAME"], os.environ[TOKEN_VARIABLE])
    return 0 if wake_when_due(app, say=lambda line: print(line, flush=True)) else 1


if __name__ == "__main__":
    sys.exit(main())
