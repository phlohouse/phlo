"""Run the core quality checks on real data through the installed quality backend.

The plugins only validate arguments and ask the ``quality_backend`` capability
for a check, so these tests resolve the real provider (phlo-pandera in the
workspace) and execute the checks on DataFrames, the way an asset run does.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from phlo.application import discovery
from phlo.exceptions import PhloConfigError
from phlo_core.quality.freshness_check import FreshnessCheckPlugin
from phlo_core.quality.null_check import NullCheckPlugin
from phlo_core.quality.schema_check import SchemaCheckPlugin
from phlo_core.quality.uniqueness_check import UniquenessCheckPlugin

pytest.importorskip("phlo_pandera")


def _run(check, frame: pd.DataFrame):
    return check.execute(frame, None)


def test_null_check_fails_on_nulls_and_respects_the_threshold() -> None:
    frame = pd.DataFrame({"id": [1, 2, None, 4]})

    assert not _run(NullCheckPlugin().create_check(columns=["id"]), frame).passed
    assert _run(NullCheckPlugin().create_check(columns=["id"], allow_threshold=0.25), frame).passed
    assert _run(NullCheckPlugin().create_check(columns=["id"]), frame.dropna()).passed


def test_null_check_fails_when_the_column_is_missing() -> None:
    result = _run(NullCheckPlugin().create_check(columns=["email"]), pd.DataFrame({"id": [1]}))

    assert not result.passed


def test_uniqueness_check_detects_duplicate_composite_keys() -> None:
    frame = pd.DataFrame({"site": ["a", "a", "b"], "day": [1, 1, 1]})
    plugin = UniquenessCheckPlugin()

    assert _run(plugin.create_check(columns=["site"]), frame.iloc[[0, 2]]).passed
    # Both rows of a duplicated key count: 2 of 3 rows.
    assert not _run(plugin.create_check(columns=["site", "day"]), frame).passed
    assert _run(plugin.create_check(columns=["site", "day"], allow_threshold=0.7), frame).passed


def test_freshness_check_compares_the_newest_row_with_the_reference_time() -> None:
    reference = datetime(2026, 1, 2, 12, tzinfo=UTC)
    frame = pd.DataFrame(
        {"loaded_at": [reference - timedelta(hours=5), reference - timedelta(hours=1)]}
    )
    plugin = FreshnessCheckPlugin()

    fresh = plugin.create_check(
        timestamp_column="loaded_at", max_age_hours=2, reference_time=reference
    )
    stale = plugin.create_check(
        timestamp_column="loaded_at", max_age_hours=0.5, reference_time=reference
    )
    assert _run(fresh, frame).passed
    assert not _run(stale, frame).passed


def test_schema_check_runs_a_pandera_model() -> None:
    import pandera.pandas as pa

    class Orders(pa.DataFrameModel):
        order_id: int = pa.Field(gt=0)

    check = SchemaCheckPlugin().create_check(schema=Orders)

    assert _run(check, pd.DataFrame({"order_id": [1, 2]})).passed
    assert not _run(check, pd.DataFrame({"order_id": [1, -2]})).passed


@pytest.mark.parametrize(
    ("plugin", "arguments"),
    [
        (NullCheckPlugin(), {"columns": "id"}),
        (NullCheckPlugin(), {"columns": ["id"], "allow_threshold": "low"}),
        (NullCheckPlugin(), {"columns": ["id"], "unknown": 1}),
        (UniquenessCheckPlugin(), {"columns": [1]}),
        (FreshnessCheckPlugin(), {"timestamp_column": "ts"}),
        (
            FreshnessCheckPlugin(),
            {"timestamp_column": "ts", "max_age_hours": 1, "reference_time": "now"},
        ),
    ],
)
def test_malformed_arguments_are_refused_before_reaching_the_backend(plugin, arguments) -> None:
    with pytest.raises(TypeError):
        plugin.create_check(**arguments)


def test_checks_fail_closed_without_a_quality_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """No silent fallback to a specific provider: the user is told what to install."""
    monkeypatch.setattr(discovery, "resolve_capability", lambda family, name=None: None)
    monkeypatch.setattr(discovery, "discover_capabilities", lambda **_: None)

    with pytest.raises(PhloConfigError, match="install a quality provider such as phlo-pandera"):
        NullCheckPlugin().create_check(columns=["id"])
