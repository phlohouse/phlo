"""Pause Python's cyclic garbage collector while a process loads definitions.

Loading Dagster, dlt, pandas and every phlo definition allocates millions of
long-lived objects. Each allocation burst triggers the cyclic collector, which
walks the growing heap again and again (about 700 collections, 0.5-0.9 s of a
3.5 s definitions load) and finds almost nothing to free: these objects live
for the whole process.

:func:`pause` turns the collector off at process start. :func:`resume` moves
everything allocated so far into the permanent generation (``gc.freeze``),
which later collections skip, and turns the collector back on, so the run
itself collects garbage as usual. ``resume`` only re-enables a collector that
:func:`pause` turned off, and does nothing on later calls.
"""

from __future__ import annotations

import gc

_paused = False


def pause() -> None:
    """Turn the cyclic collector off until :func:`resume`, if it is on."""
    global _paused
    if gc.isenabled():
        gc.disable()
        _paused = True


def resume() -> None:
    """Freeze what is loaded and turn the collector back on, if :func:`pause` turned it off."""
    global _paused
    if not _paused:
        return
    _paused = False
    gc.freeze()
    gc.enable()
