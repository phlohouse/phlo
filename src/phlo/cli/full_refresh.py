"""``--full-refresh``: rebuild the selected tables, the same for every orchestrator."""

from __future__ import annotations

from typing import TYPE_CHECKING

import click

if TYPE_CHECKING:
    from collections.abc import Collection

full_refresh_option = click.option(
    "--full-refresh",
    is_flag=True,
    help="Rebuild the selected tables from scratch instead of adding to them",
)


def refuse_full_refresh_of_a_day(full_refresh: bool, partitions: Collection[str]) -> None:
    """A rebuild for one day would leave the table with that day alone."""
    if full_refresh and partitions:
        raise click.UsageError(
            "--full-refresh rebuilds whole tables, not days. Leave out the partition, "
            "or leave out --full-refresh to build only that partition."
        )


def rebuild_words(selection: str) -> str:
    """What a dry run says when the assets are only looked up where the run happens."""
    return (
        f"Every table that {selection} selects is rebuilt from scratch. "
        "Nothing runs if one of its assets does not support that.\n"
    )
