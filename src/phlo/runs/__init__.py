"""The local record of what each run did, and the tree read back from it.

Every run phlo executes inside a project appends its events (steps, stages,
log lines, queries, commits) to a journal under ``.phlo/runs``. The journal
needs no service: it is plain files in the project, written by the process
doing the work, and read by ``phlo logs --run``.

- :mod:`phlo.runs.journal` writes and reads the journal.
- :mod:`phlo.runs.tree` turns one run's events into a tree of attempts,
  stages and the work done under each.
- :mod:`phlo.runs.render` prints that tree for a terminal.
"""

from __future__ import annotations
