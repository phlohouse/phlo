"""Quality sync mapping driven by backend-neutral check descriptions."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import phlo_openmetadata.quality_sync as quality_sync
import pytest
from phlo_openmetadata.quality_sync import QualityCheckMapper

from phlo.capabilities import QualityCheckDescription

_KINDS = {
    "not_null": QualityCheckDescription("not_null", ("a", "b"), {"allow_threshold": 0.1}),
    "range": QualityCheckDescription("range", ("a",), {"min_value": 1, "max_value": 5}),
    "unique": QualityCheckDescription("unique", ("a",)),
    "count": QualityCheckDescription("count", (), {"min_rows": 1, "max_rows": 9}),
    "freshness": QualityCheckDescription("freshness", ("ts",), {"max_age_hours": 24}),
    "custom_sql": QualityCheckDescription("custom_sql", (), {"sql": "select 1"}, name="my sql"),
}


@pytest.fixture
def describe(monkeypatch: pytest.MonkeyPatch):
    def install(described: QualityCheckDescription | None) -> None:
        monkeypatch.setattr(quality_sync, "describe_check", lambda _check: described)

    return install


@pytest.mark.parametrize("kind", sorted(_KINDS))
def test_every_kind_maps_to_a_full_definition(describe: Any, kind: str) -> None:
    describe(_KINDS[kind])
    definition = QualityCheckMapper.map_check_to_openmetadata_test_definition(
        object(), "svc.db.schema.tbl"
    )
    assert definition
    assert QualityCheckMapper._get_parameter_definition(object())
    assert QualityCheckMapper._get_parameter_values(object())
    assert QualityCheckMapper._get_test_description(object()) != "Quality check"
    assert QualityCheckMapper._get_test_name(object())


def test_entity_scope_follows_kind(describe: Any) -> None:
    describe(_KINDS["range"])
    assert QualityCheckMapper._get_entity_type(object()) == "COLUMN"
    assert "::columns::a>" in QualityCheckMapper._get_entity_link(object(), "t")
    describe(_KINDS["unique"])
    assert QualityCheckMapper._get_entity_type(object()) == "COLUMN"
    describe(QualityCheckDescription("unique", ("a", "b")))
    assert QualityCheckMapper._get_entity_type(object()) == "TABLE"
    describe(_KINDS["count"])
    assert QualityCheckMapper._get_entity_type(object()) == "TABLE"


def test_unrecognised_check_degrades_to_generic(describe: Any) -> None:
    describe(None)
    assert QualityCheckMapper._get_entity_type(object()) == "TABLE"
    assert QualityCheckMapper._get_parameter_definition(object()) == []
    assert QualityCheckMapper._get_parameter_values(object()) == []
    assert QualityCheckMapper._get_test_description(object()) == "Quality check"
    assert QualityCheckMapper._get_test_name(object()) == "object"


def test_describe_check_discovers_backends_once_and_asks_each(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backends: list[Any] = []
    registry = SimpleNamespace(list=lambda _family: backends)
    calls: list[int] = []

    def discover() -> None:
        calls.append(1)
        backends.append(
            SimpleNamespace(
                provider=SimpleNamespace(
                    describe_check=lambda check: _KINDS["unique"] if check == "hit" else None
                )
            )
        )

    monkeypatch.setattr(quality_sync, "get_capability_registry", lambda: registry)
    monkeypatch.setattr(quality_sync, "discover_capabilities", discover)
    assert quality_sync.describe_check("hit") is _KINDS["unique"]
    assert quality_sync.describe_check("miss") is None
    assert calls == [1]


def test_describe_check_survives_discovery_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(
        quality_sync, "get_capability_registry", lambda: SimpleNamespace(list=lambda _f: [])
    )
    monkeypatch.setattr(quality_sync, "discover_capabilities", broken)
    assert quality_sync.describe_check(object()) is None
