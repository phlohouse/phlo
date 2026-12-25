"""Running Sling's command: where its output goes, and what is read from it."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from phlo_sling.runtime import SlingRunError, run_sling


def _sling(script: str) -> SimpleNamespace:
    return SimpleNamespace(_build_command=lambda: [sys.executable, "-c", script])


# The unit tests' stand-in for run_sling is set on the module; this name is the real one.
def test_rows_are_read_and_output_stays_off_stdout(capfd: pytest.CaptureFixture[str]) -> None:
    rows = run_sling(
        _sling('print(\'INF \\x1b[32minserted 1,203 rows\\x1b[0m into "public"."out" in 0 secs\')')
    )
    assert rows == 1203
    printed = capfd.readouterr()
    assert printed.out == ""
    assert "1,203 rows" in printed.err


def test_no_count_is_not_a_count_of_zero() -> None:
    assert run_sling(_sling("print('No data or records found in stream')")) is None


def test_the_error_says_what_sling_said() -> None:
    script = (
        "print('fatal:\\n~ SQL Error for:\\nselect 1\\n"
        'ERROR: column "x" does not exist\\n\\n  sling assist --id 3N\'); raise SystemExit(1)'
    )
    with pytest.raises(SlingRunError, match='column "x" does not exist'):
        run_sling(_sling(script))
