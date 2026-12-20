"""The host-side default partition key matches Dagster's daily partition."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone

import dagster as dg
import pytest

from phlo_dagster.partition_keys import last_daily_partition_key
from phlo_dagster.partitions import daily_partition


@pytest.mark.parametrize(
    "moment",
    [
        datetime(2026, 12, 12, 17, 0, tzinfo=UTC),
        # Midnight in London, during summer time (23:00 UTC the day before).
        datetime(2026, 6, 30, 22, 59, 59, tzinfo=UTC),
        datetime(2026, 6, 30, 23, 0, 0, tzinfo=UTC),
        datetime(2026, 6, 30, 23, 0, 1, tzinfo=UTC),
        # Midnight in London during winter time is midnight UTC.
        datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC),
        datetime(2025, 12, 31, 23, 59, 59, tzinfo=UTC),
        # Clock changes.
        datetime(2026, 3, 29, 0, 30, tzinfo=UTC),
        datetime(2026, 10, 25, 0, 30, tzinfo=UTC),
        datetime(2026, 10, 25, 23, 30, tzinfo=UTC),
        # A caller in another timezone.
        datetime(2026, 7, 1, 1, 30, tzinfo=timezone(timedelta(hours=5))),
        # Around the first partition.
        datetime(2025, 1, 2, 0, 0, 1, tzinfo=UTC),
        datetime(2025, 1, 1, 23, 59, tzinfo=UTC),
        datetime(2024, 12, 30, 12, 0, tzinfo=UTC),
    ],
)
def test_the_key_matches_dagster(moment: datetime) -> None:
    with dg.partition_loading_context(effective_dt=moment):
        expected = daily_partition.get_last_partition_key()

    assert last_daily_partition_key(moment) == expected


def test_a_naive_time_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone"):
        last_daily_partition_key(datetime.now(UTC).replace(tzinfo=None))


def test_the_cli_path_does_not_import_dagster() -> None:
    code = (
        "import sys, phlo_dagster.cli_materialize, phlo_dagster.partition_keys;"
        "print('dagster' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "False"


def test_every_public_name_of_the_package_still_resolves() -> None:
    import phlo_dagster

    assert set(phlo_dagster.__all__) == set(phlo_dagster._EXPORTS)
    for name in phlo_dagster.__all__:
        assert getattr(phlo_dagster, name) is not None
    with pytest.raises(AttributeError):
        _ = phlo_dagster.not_a_name  # type: ignore[attr-defined]  # reason: checks the miss
