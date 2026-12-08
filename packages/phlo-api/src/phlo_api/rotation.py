"""Keep notebook schedules running across ``phlo secrets rotate PHLO_NOTEBOOK_SCHEDULE_KEY``.

Each schedule carries the API's HMAC over itself and the notebook's code, and
the scheduler runs only schedules whose signature matches (see
``notebook_signing``). A new key alone would pause every schedule, so ``apply``
re-signs, with the new key, exactly the schedules the old key had signed. A
schedule whose signature was already invalid (its notebook was edited since) is
left alone and stays paused, as before.
"""

from __future__ import annotations

from dataclasses import replace

from phlo_api import notebook_files as files
from phlo_api import notebook_signing as signing


def resign_notebook_schedules(context) -> None:
    """Re-sign every validly signed notebook schedule from ``context.old`` to ``context.new``."""
    summaries, _ = files.list_notebooks(context.root)
    for summary in summaries:
        try:
            document = files.read_notebook(context.root, summary.path)
        except (OSError, ValueError):
            continue
        schedule = document.settings.schedule
        if schedule is None or not signing.verify(context.old, document):
            continue
        signed = signing.sign(
            context.new, document.path, replace(schedule, signature=None), document
        )
        files.write_notebook(
            context.root,
            document.path,
            list(document.cells),
            document.digest,
            replace(document.settings, schedule=signed),
        )
