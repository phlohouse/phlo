"""phlo monitor: a live terminal view of a phlo lakehouse.

The ``monitor`` command (``phlo_monitor.cli``) starts the screen, a compiled
program found by ``phlo_monitor.screen``, which reads the lakehouse through
``phlo monitor --feed`` (``phlo.monitor.feed``).
"""

from __future__ import annotations

from phlo_monitor.screen import ScreenMissing, binary_path, target

__all__ = ["ScreenMissing", "binary_path", "target"]
