"""Which services regulated mode takes: each says so itself, and the operator can accept others."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from phlo.plugins.compose import ComposeGenerator
from phlo.plugins.discovery.regulated_support import REGULATED_LABEL, RegulatedSupport
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.security.gating import NOT_AS_DECLARED, NOT_REVIEWED, validate_service_selection
from phlo.security.validation import (
    RegulatedValidationReport,
    _check_services,
    _record_operator_allowed_surfaces,
)

FITS = {"labels": {REGULATED_LABEL: "yes: Only the stack reaches it."}}
OPEN = {"labels": {REGULATED_LABEL: "no: It opens PostgreSQL around phlo's permissions."}}


@pytest.fixture(autouse=True)
def _reset_config_cache():
    from phlo.infrastructure.config import clear_config_cache

    clear_config_cache()
    yield
    clear_config_cache()


def _service(name: str, **definition) -> ServiceDefinition:
    return ServiceDefinition.from_dict(
        {"name": name, "description": name, "image": name, **definition}, None
    )


def _generated(tmp_path: Path, *services: ServiceDefinition) -> dict:
    text = ComposeGenerator(ServiceDiscovery()).generate_compose(list(services), tmp_path)
    return yaml.safe_load(text)["services"]


def test_every_service_of_phlo_says_whether_it_fits() -> None:
    silent = [n for n, s in ServiceDiscovery().discover().items() if s.regulated is None]
    assert silent == []


def test_a_lake_with_sign_in_fits_and_what_goes_around_phlo_does_not() -> None:
    lake = [
        *("dagster", "dagster-code", "dagster-daemon", "postgres", "minio", "nessie", "trino"),
        *("phlo-api", "observatory", "trino-preview", "gateway", "oauth2-proxy"),
    ]
    around = ["airflow", "dex", "hasura", "openmetadata", "pgweb", "postgrest", "superset"]
    selection = validate_service_selection([*lake, *around])
    assert selection.allowed == sorted(lake)
    assert sorted(selection.refused) == around
    assert "one user for everybody" in selection.describe_refused()


def test_a_service_that_nobody_looked_at_is_refused() -> None:
    assert validate_service_selection(["mystery"]).refused == {"mystery": NOT_REVIEWED}


@pytest.mark.parametrize("service", ["pgweb", "mystery"])
@pytest.mark.parametrize(
    ("surfaces", "accepted"),
    [
        (lambda name: {name: {"allow": True}}, True),
        (lambda name: {name: {"allow": "yes"}}, False),
        (lambda name: {name: True}, False),
        (lambda name: {"another": {"allow": True}}, False),
        (lambda name: None, False),
    ],
)
def test_only_the_operator_naming_a_service_accepts_it(service, surfaces, accepted) -> None:
    selection = validate_service_selection([service], surfaces=surfaces(service))
    assert selection.accepted_by_operator == ([service] if accepted else [])
    assert list(selection.refused) == ([] if accepted else [service])
    assert selection.allowed == []


def test_the_container_says_it_where_the_package_is_not_installed(tmp_path: Path) -> None:
    fits = _service("fits", regulated={"supported": True, "because": "It costs $5."})
    not_it = _service("not-it", regulated={"supported": False, "because": "It is open."})
    containers = _generated(tmp_path, fits, not_it)

    selection = validate_service_selection(containers, containers=containers)
    assert selection.allowed == ["fits"]
    assert selection.refused == {"not-it": "It is open."}
    assert RegulatedSupport.from_container(containers["fits"]) == fits.regulated


@pytest.mark.parametrize(
    "labels", [{REGULATED_LABEL: "yes: trust me"}, [f"{REGULATED_LABEL}=yes: trust me"]]
)
def test_a_service_written_in_phlo_yaml_cannot_vouch_for_itself(tmp_path: Path, labels) -> None:
    own = ServiceDefinition.from_inline("own", {"image": "own", "labels": labels})
    containers = _generated(tmp_path, own)
    assert validate_service_selection(containers, containers=containers).refused == {
        "own": NOT_REVIEWED
    }


def test_a_service_in_the_place_of_a_packages_service_does_not_count_as_it(tmp_path: Path) -> None:
    own = ServiceDefinition.from_inline("postgres", {"image": "own"})
    containers = _generated(tmp_path, own)
    selection = validate_service_selection(containers, containers=containers)
    assert selection.refused == {"postgres": NOT_AS_DECLARED}
    accepted = {"postgres": {"allow": True}}
    selection = validate_service_selection(containers, containers=containers, surfaces=accepted)
    assert selection.accepted_by_operator == ["postgres"]


@pytest.mark.parametrize(
    "value",
    [
        True,
        {"supported": True},
        {"supported": "yes", "because": "It is fine."},
        {"supported": True, "because": " "},
        {"supported": True, "because": "It is fine.", "else": 1},
    ],
)
def test_a_definition_has_to_say_whether_and_why(value) -> None:
    with pytest.raises(ValueError, match="odd: regulated"):
        _service("odd", regulated=value)


def _project(monkeypatch: pytest.MonkeyPatch, root: Path, settings: dict, services: dict) -> None:
    (root / "phlo.yaml").write_text(yaml.safe_dump({"name": "demo", **settings}))
    (root / ".phlo").mkdir()
    (root / ".phlo/docker-compose.yml").write_text(yaml.safe_dump({"services": services}))
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(root))
    monkeypatch.delenv("PHLO_ENABLED_SERVICES", raising=False)


def test_what_runs_counts_also_when_phlo_yaml_does_not_name_it(monkeypatch, tmp_path) -> None:
    _project(monkeypatch, tmp_path, {}, {"postgres": FITS, "pgweb": OPEN})
    report = RegulatedValidationReport(regulated_enabled=True, passed=True)

    _check_services(report)

    assert report.passed is False
    [error] = report.errors
    assert "Refused services: pgweb (It opens PostgreSQL" in error
    assert "surfaces.<service>.allow: true" in error


def test_an_accepted_service_passes_with_a_warning_and_an_audit_record(
    monkeypatch, tmp_path
) -> None:
    _project(monkeypatch, tmp_path, {"surfaces": {"pgweb": {"allow": True}}}, {"pgweb": {}})
    events = []

    class Emitter:
        def emit(self, event, **_):
            events.append(event)

    monkeypatch.setattr("phlo.audit.events.create_default_emitter", lambda surface: Emitter())
    report = RegulatedValidationReport(regulated_enabled=True, passed=True)

    _check_services(report)

    assert [(e.action, e.resource_id, e.decision, e.reason_code) for e in events] == [
        ("regulated.surface.allow", "pgweb", "allow", "operator_surface_allow")
    ]
    assert report.passed is True
    assert any("pgweb" in warning for warning in report.warnings)


def test_nothing_is_recorded_when_the_operator_accepted_nothing() -> None:
    report = RegulatedValidationReport(regulated_enabled=True, passed=True)
    _record_operator_allowed_surfaces(report, [])
    assert report.warnings == []
