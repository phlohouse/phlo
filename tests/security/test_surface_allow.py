"""Unsupported regulated-mode services stay blocked unless phlo.yaml opts in.

``surfaces.<service>.allow: true`` lets the operator run pgweb and
OpenMetadata under regulated mode; the choice is warned about and recorded
as a canonical audit event during regulated validation.
"""

from __future__ import annotations

import pytest

from phlo.security import gating
from phlo.security.gating import (
    UnsupportedSurfaceError,
    check_service_allowed,
    is_service_allowed,
    validate_service_selection,
)
from phlo.security.validation import RegulatedValidationReport, _record_operator_allowed_surfaces


@pytest.fixture(autouse=True)
def _reset_config_cache():
    from phlo.infrastructure.config import clear_config_cache

    clear_config_cache()
    yield
    clear_config_cache()


def _project(monkeypatch: pytest.MonkeyPatch, tmp_path, text: str) -> None:
    (tmp_path / "phlo.yaml").write_text(text)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))


@pytest.mark.parametrize("service", ["pgweb", "openmetadata", "openmetadata-server"])
def test_unsupported_services_stay_blocked_by_default(monkeypatch, tmp_path, service) -> None:
    _project(monkeypatch, tmp_path, "name: demo\n")

    with pytest.raises(UnsupportedSurfaceError):
        check_service_allowed(service, regulated=True)
    selection = validate_service_selection([service], regulated=True)
    assert [b["service"] for b in selection["blocked"]] == [service]
    assert selection["operator_allowed"] == []


def test_allow_true_lets_the_operator_run_the_service_with_a_warning(monkeypatch, tmp_path) -> None:
    _project(monkeypatch, tmp_path, "surfaces:\n  pgweb:\n    allow: true\n")
    warnings: list[str] = []
    monkeypatch.setattr(gating.logger, "warning", lambda event, **kw: warnings.append(event))

    assert is_service_allowed("pgweb", regulated=True) is True
    assert warnings == ["unsupported_surface_allowed_in_regulated_mode"]
    selection = validate_service_selection(["pgweb", "openmetadata"], regulated=True)
    assert selection["allowed"] == ["pgweb"]
    assert selection["operator_allowed"] == ["pgweb"]
    assert [b["service"] for b in selection["blocked"]] == ["openmetadata"]


def test_allow_must_be_literally_true(monkeypatch, tmp_path) -> None:
    _project(monkeypatch, tmp_path, "surfaces:\n  pgweb:\n    allow: 'yes'\n")

    assert is_service_allowed("pgweb", regulated=True) is False


def test_allow_is_per_service_and_does_not_open_unknown_services(monkeypatch, tmp_path) -> None:
    _project(
        monkeypatch, tmp_path, "surfaces:\n  pgweb:\n    allow: true\n  mystery:\n    allow: true\n"
    )

    assert is_service_allowed("openmetadata", regulated=True) is False
    assert is_service_allowed("mystery", regulated=True) is False


def test_allow_changes_nothing_outside_regulated_mode(monkeypatch, tmp_path) -> None:
    _project(monkeypatch, tmp_path, "name: demo\n")

    assert is_service_allowed("pgweb", regulated=False) is True


def test_operator_allowed_surfaces_are_recorded_as_audit_events(monkeypatch) -> None:
    events = []

    class Emitter:
        def emit(self, event, **_):
            events.append(event)

    monkeypatch.setattr("phlo.audit.events.create_default_emitter", lambda surface: Emitter())
    report = RegulatedValidationReport(regulated_enabled=True, passed=True)

    _record_operator_allowed_surfaces(report, ["pgweb"])

    assert [(e.action, e.resource_id, e.decision, e.reason_code) for e in events] == [
        ("regulated.surface.allow", "pgweb", "allow", "operator_surface_allow")
    ]
    assert report.passed is True
    assert any("pgweb" in warning for warning in report.warnings)
