"""What the host did to put a change live, step by step, for the page that shows how it went."""

from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from phlo.changes.records import Step
from phlo.logging import get_logger
from phlo.runs.journal import journal_root, list_runs, run_events
from phlo.runs.tree import build_run_tree, step_cause

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable
    from pathlib import Path

logger = get_logger(__name__)

# Enough for a long error, and a record of hundreds of tables stays small.
_SAID = 4000


@contextmanager
def step(steps: list[Step], name: str) -> Generator[Step]:
    """Note how long the block took, and what went wrong when it raises."""
    now = Step(name=name, seconds=0.0)
    steps.append(now)
    begun = time.monotonic()
    try:
        yield now
    except Exception as exc:
        now.failed, now.said = True, getattr(exc, "message", str(exc))[:_SAID]
        raise
    finally:
        now.seconds = round(time.monotonic() - begun, 1)


def built(root: Path, assets: Iterable[str], since: datetime) -> list[Step]:
    """Each of ``assets`` that a run built after ``since``, from what the runs wrote down."""
    folder = journal_root(root)
    if folder is None or not folder.is_dir():
        return []
    wanted = {asset.replace("/", ".") for asset in assets}
    found: dict[str, Step] = {}
    try:
        # The newest is first, and the last word about a table is the one that counts.
        for run in reversed(list_runs(folder, since=since)):
            if not run.started_at or _moment(run.started_at) < since:
                continue
            for part in build_run_tree(run.run_id, run_events(folder, run.run_id)).steps:
                for asset in part.assets:
                    alone = part.about(asset)
                    if alone is None or asset.replace("/", ".") not in wanted:
                        continue
                    found.pop(asset, None)
                    found[asset] = Step(
                        name=asset,
                        seconds=round((alone.last.node.duration_ms or 0) / 1000, 1),
                        failed=alone.failed,
                        said=step_cause(alone).message[:_SAID] if alone.failed else "",
                    )
    except (OSError, ValueError):
        # The tables are built either way; only the details are missing.
        logger.warning("change_steps_unknown", exc_info=True)
    return list(found.values())


def _moment(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


__all__ = ["built", "step"]
