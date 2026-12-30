"""What people call the jobs that phlo makes by itself.

An orchestrator's id says how a job was made, such as ``schedule_0_6_*_*_*``. A name
says what it builds and when: "orders and payments, every day at 06:00". A name that
the project gives in ``descriptions/`` (:mod:`phlo.descriptions`) wins over these.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.backup.cron import in_words

if TYPE_CHECKING:
    from collections.abc import Sequence

    from phlo.capabilities.orchestrator_reads import OrchestratorAsset

#: The job that builds whichever tables it is asked for.
SELECTED_TABLES = "Selected tables"
SELECTED_TABLES_ABOUT = "Builds only the tables that each run asks for."
#: The tag of a job in the project's own code that says what people call it.
JOB_NAME_TAG = "phlo/name"
_NAMED = 2


def tables_in_words(assets: Sequence[OrchestratorAsset]) -> str:
    """One or two tables by name, and more of them by their number and what they share."""
    if len(assets) > _NAMED:
        groups = {asset.group for asset in assets}
        group = next(iter(groups)) if len(groups) == 1 else None
        return f"{len(assets)} {group} tables" if group else f"{len(assets)} tables"
    names = {_table_name(asset) for asset in assets}
    if len(names) < len(assets):
        names = {asset.key[-1] for asset in assets}
    return " and ".join(sorted(names)) or "no tables"


def _table_name(asset: OrchestratorAsset) -> str:
    """What the table is called in the lakehouse: ``orders``, where a loader says ``dlt_orders``."""
    return str(asset.metadata.get("phlo/relation") or asset.key[-1]).split(".")[-1]


def schedule_name(expression: str, assets: Sequence[OrchestratorAsset]) -> str:
    """The name of the job that builds ``assets`` on a cron schedule."""
    return f"{tables_in_words(assets)}, {in_words(expression) or expression}"


def schedule_about(expression: str, assets: Sequence[OrchestratorAsset], timezone: str) -> str:
    """What that job does, in a sentence."""
    when = in_words(expression) or f"on the schedule {expression}"
    return f"Builds {tables_in_words(assets)} {when} ({timezone})."


def watch_name(watched: OrchestratorAsset) -> str:
    """The name of the job that a change in a table's source starts."""
    return f"{tables_in_words([watched])}, when its source changes"


def watch_about(watched: OrchestratorAsset, assets: Sequence[OrchestratorAsset]) -> str:
    """What that job does, in a sentence."""
    source = tables_in_words([watched])
    return f"Builds {tables_in_words(assets)} when the source of {source} changes."


__all__ = [
    "JOB_NAME_TAG",
    "SELECTED_TABLES",
    "SELECTED_TABLES_ABOUT",
    "schedule_about",
    "schedule_name",
    "tables_in_words",
    "watch_about",
    "watch_name",
]
