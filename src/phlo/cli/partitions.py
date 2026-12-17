"""Parse the partitions ``phlo materialize`` should build, for any orchestrator."""

from __future__ import annotations

from datetime import date, timedelta

import click


def parse_partitions(partition: str | None, partition_range: str | None) -> list[str]:
    """The partitions to build, in order, from ``--partition`` or ``--partition-range``.

    ``--partition`` takes one key or a comma-separated list; ``--partition-range``
    takes ``START..END`` (daily, both ends included).
    """
    if partition is not None and partition_range is not None:
        raise click.UsageError("Pass --partition or --partition-range, not both.")
    if partition_range is not None:
        start_text, sep, end_text = partition_range.partition("..")
        try:
            if not sep:
                raise ValueError
            start = date.fromisoformat(start_text.strip())
            end = date.fromisoformat(end_text.strip())
        except ValueError:
            raise click.UsageError(
                f"--partition-range {partition_range!r}: expected START..END, "
                "for example 2026-08-04..2026-08-09."
            ) from None
        if end < start:
            raise click.UsageError(f"--partition-range {partition_range!r}: END is before START.")
        return [(start + timedelta(days=day)).isoformat() for day in range((end - start).days + 1)]
    if partition is None:
        return []
    keys = [key.strip() for key in partition.split(",")]
    if any(not key for key in keys):
        raise click.UsageError(f"--partition {partition!r}: empty partition in the list.")
    repeated = sorted({key for key in keys if keys.count(key) > 1})
    if repeated:
        raise click.UsageError(f"--partition lists {', '.join(repeated)} more than once.")
    return keys
