"""Tests that pyarrow keeps converting timezone-aware datetimes to UTC.

Pandera sets ``PYARROW_IGNORE_TIMEZONE=1`` on import, which makes pyarrow
store aware datetimes at their local wall-clock time. Importing phlo, before
or after Pandera, must undo that. Import order is per process, so the
end-to-end checks run in a fresh interpreter.
"""

from __future__ import annotations

import subprocess
import sys
from textwrap import dedent

import pytest

from phlo import _arrow_timezones
from phlo._arrow_timezones import VARIABLE, keep_arrow_timezones

# 12:00 at UTC+2 is 10:00 UTC.
CHECK = dedent(
    """
    import datetime as dt
    import pyarrow as pa

    value = dt.datetime(2024, 1, 1, 12, tzinfo=dt.timezone(dt.timedelta(hours=2)))
    stored = pa.array([value]).cast(pa.int64())[0].as_py()
    rows = pa.Table.from_pylist([{"at": value}])["at"].cast(pa.int64())[0].as_py()
    print(stored, rows)
    """
)
UTC_MICROS = 1_704_103_200_000_000


def _run(imports: str, after: str = CHECK) -> str:
    result = subprocess.run(
        [sys.executable, "-c", imports + "\n" + after],
        capture_output=True,
        check=True,
        text=True,
        env={"PATH": "/usr/bin:/bin"},
    )
    return result.stdout.split()[-2:]


@pytest.mark.parametrize("imports", ["import pandera\nimport phlo", "import phlo\nimport pandera"])
def test_aware_datetimes_stay_utc_whichever_imports_first(imports: str) -> None:
    assert _run(imports) == [str(UTC_MICROS)] * 2


def test_pandera_alone_shows_the_shift_this_guards_against() -> None:
    shifted = UTC_MICROS + 2 * 3600 * 1_000_000
    assert _run("import pandera") == [str(shifted)] * 2


def test_migration_staging_keeps_offsets() -> None:
    stage = dedent(
        """
        import datetime as dt
        import pyarrow as pa
        import pyarrow.parquet as pq
        from phlo.migrations.executor import _stage_chunk_parquet

        value = dt.datetime(2024, 1, 1, 12, tzinfo=dt.timezone(dt.timedelta(hours=2)))
        path = _stage_chunk_parquet([{"id": 1, "at": value}])
        at = pq.read_table(path)["at"].cast(pa.timestamp("us", "UTC")).cast(pa.int64())
        print(at[0].as_py(), "staged")
        path.unlink()
        """
    )
    assert _run("import pandera", stage) == [str(UTC_MICROS), "staged"]


def test_clears_the_switch_without_pyspark(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, "1")
    monkeypatch.setattr(_arrow_timezones, "find_spec", lambda name: None)

    keep_arrow_timezones()

    assert _arrow_timezones.os.environ[VARIABLE] == ""


def test_leaves_the_switch_for_pyspark(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, "1")
    monkeypatch.setattr(_arrow_timezones, "find_spec", lambda name: object())

    keep_arrow_timezones()

    assert _arrow_timezones.os.environ[VARIABLE] == "1"
