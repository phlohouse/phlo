"""Deliver a Ctrl-C again when Python discarded it.

Python raises ``KeyboardInterrupt`` wherever the main thread happens to be.
Inside a callback that cannot raise (a finaliser, or a call made from C or
Rust, as pydantic does while modules load) it prints "Exception ignored in" and
carries on, so the command would run to its end although it was cancelled.

Imported for its side effect before the rest of the command line loads.
"""

from __future__ import annotations

import _thread
import contextlib
import os
import signal
import sys
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sys import UnraisableHookArgs

# Long enough for the callback that swallowed it to be over.
_AGAIN_AFTER_SECONDS = 0.1

_report_unraisable = sys.unraisablehook


def _interrupt() -> None:
    if os.name == "posix":
        # A real signal also wakes a main thread that waits in a system call.
        os.kill(os.getpid(), signal.SIGINT)
    else:
        _thread.interrupt_main()


def _on_unraisable(unraisable: UnraisableHookArgs) -> None:
    if not issubclass(unraisable.exc_type, KeyboardInterrupt):
        _report_unraisable(unraisable)
        return
    again = threading.Timer(_AGAIN_AFTER_SECONDS, _interrupt)
    again.daemon = True
    # No thread can start once the interpreter is shutting down, which is what was asked for.
    with contextlib.suppress(RuntimeError):
        again.start()


sys.unraisablehook = _on_unraisable
