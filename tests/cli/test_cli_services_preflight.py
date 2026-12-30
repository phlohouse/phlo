"""Tests for ``phlo services preflight`` (production readiness command)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("installed_once")

# An HTTP API service: production requires sign-in on it unless turned off.
_API_SERVICE = (
    "  phlo-api:\n"
    "    image: x\n"
    "    environment:\n"
    "      PHLO_AUTHORIZATION_MODE: ${PHLO_AUTHORIZATION_MODE:-required}\n"
)


def _setup_project(tmp_path: Path, *, environment: str = "production", api: bool = True) -> Path:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text(f"PHLO_ENVIRONMENT={environment}\n")
    (phlo_dir / ".env.local").write_text(
        "POSTGRES_PASSWORD=independent-postgres\nMINIO_ROOT_PASSWORD=independent-minio\n"
    )
    (phlo_dir / ".env.local").chmod(0o600)
    (phlo_dir / "docker-compose.yml").write_text(
        "# Dev mode: false\nservices:\n  postgres:\n    image: x\n" + (_API_SERVICE if api else "")
    )
    return phlo_dir


@pytest.fixture()
def isolated_config(monkeypatch: pytest.MonkeyPatch):
    """Make config-dependent checks deterministic regardless of ambient setup."""
    # Real plugin discovery would instantiate every installed provider (and
    # cache their settings) from this temporary project.
    monkeypatch.setattr(
        "phlo.cli.commands.services.preflight.discover_readiness_capabilities", lambda: None
    )
    monkeypatch.setattr(
        "phlo.config.project.get_configured_authorization_backend_name",
        lambda: "canonical",
    )
    monkeypatch.setattr(
        "phlo.capabilities.resolver.resolve_capability",
        lambda capability, backend: (
            object() if capability == "authorization_policy_backend" else None
        ),
    )

    class _FakeRbacLoader:
        def load(self) -> dict:
            return {"policies": []}

    monkeypatch.setattr(
        "phlo.security.validation._project_rbac_loader",
        lambda: _FakeRbacLoader(),
    )


def _invoke_preflight(tmp_path: Path, *args: str, monkeypatch: pytest.MonkeyPatch, isolated_config):
    from phlo.cli.commands.services import preflight as preflight_module

    monkeypatch.chdir(tmp_path)
    return CliRunner().invoke(preflight_module.preflight_cmd, list(args))


def test_preflight_production_failure_is_nonzero_and_emits_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_config
) -> None:
    _setup_project(tmp_path)
    result = _invoke_preflight(
        tmp_path, "--production", "--json", monkeypatch=monkeypatch, isolated_config=isolated_config
    )

    assert result.exit_code != 0
    assert json.loads(result.output)["reason_code"] == "production_readiness_failed"
    payload = json.loads(result.output)["data"]
    assert payload["schema_version"] == "1"
    assert payload["environment"] == "production"
    assert payload["passed"] is False


def test_preflight_json_is_deterministic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_config
) -> None:
    _setup_project(tmp_path)

    def _run() -> dict:
        result = _invoke_preflight(
            tmp_path,
            "--production",
            "--json",
            monkeypatch=monkeypatch,
            isolated_config=isolated_config,
        )
        raw = result.output.split("Error:", 1)[0].strip()
        payload = json.loads(raw)["data"]
        payload.pop("generated_at")
        payload.pop("report_id")
        for check in payload["checks"]:
            check.pop("observation_time")
        return payload

    first = _run()
    second = _run()
    assert first == second


def test_preflight_output_file_is_written_at_0600(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_config
) -> None:
    _setup_project(tmp_path)
    output = tmp_path / "preflight.json"
    result = _invoke_preflight(
        tmp_path,
        "--production",
        "--json",
        "--output",
        str(output),
        monkeypatch=monkeypatch,
        isolated_config=isolated_config,
    )
    assert result.exit_code != 0
    assert output.exists()
    assert output.stat().st_mode & 0o7777 == 0o600
    payload = json.loads(output.read_text())
    assert payload["schema_version"] == "1"


def test_preflight_environment_defaults_from_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_config
) -> None:
    _setup_project(tmp_path, environment="production")
    result = _invoke_preflight(
        tmp_path, "--json", monkeypatch=monkeypatch, isolated_config=isolated_config
    )
    payload = json.loads(result.output)["data"]
    assert payload["environment"] == "production"


def test_preflight_dev_environment_fails_env_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_config
) -> None:
    _setup_project(tmp_path, environment="dev")
    result = _invoke_preflight(
        tmp_path, "--json", monkeypatch=monkeypatch, isolated_config=isolated_config
    )
    assert result.exit_code != 0
    payload = json.loads(result.output)["data"]
    env_check = next(c for c in payload["checks"] if c["id"] == "env.production")
    assert env_check["state"] == "failed"


def test_onboarding_starts_only_rendered_services(tmp_path, monkeypatch) -> None:
    """A project without a catalogue service (DuckLake) is not asked to start Nessie."""
    from phlo.cli.commands.services import preflight

    monkeypatch.chdir(tmp_path)
    assert preflight._onboarding_services() == preflight.ONBOARDING_SERVICES
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services:\n  observatory: {}\n  dagster: {}\n  dagster-daemon: {}\n  postgres: {}\n"
    )
    assert preflight._onboarding_services() == (
        "observatory",
        "dagster",
        "dagster-daemon",
        "postgres",
    )


def test_onboarding_starts_every_service_a_plain_start_would(tmp_path, monkeypatch) -> None:
    """Onboarding targets start whatever their profile; so does every service without one.

    A default service no onboarding target depends on still starts; other
    profile services, and malformed entries, do not.
    """
    from phlo.cli.commands.services import preflight

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services:\n"
        "  observatory: {profiles: [api]}\n"
        "  dagster: {}\n"
        "  superset: {}\n"
        "  grafana: {profiles: [observability]}\n"
        "  broken: null\n"
    )
    assert preflight._onboarding_services() == ("observatory", "dagster", "superset")


def test_onboarding_starts_the_projects_inline_services(tmp_path, monkeypatch) -> None:
    """An inline service the user declared (an S3 emulator, say) starts with the stack."""
    from phlo.cli.commands.services import preflight

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services:\n  observatory: {}\n  localstack: {}\n"
    )
    project = {
        "services": {
            "localstack": {"type": "inline", "image": "localstack/localstack:4.12"},
            "missing": {"type": "inline", "image": "x"},
            "observatory": {"enabled": True},
        }
    }
    assert preflight._inline_services(project) == ("localstack",)


def test_preflight_passes_a_production_stack_with_hardening_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing opted in: the report passes and names each option that is off."""
    for key in ("PHLO_AUDIT_HMAC_KEY", "PHLO_TLS_ENABLED", "PHLO_REGULATED", "PHLO_AUTH_DEV_MODE"):
        monkeypatch.delenv(key, raising=False)

    class _NoPolicy:
        def load(self):
            raise FileNotFoundError("Roles config not found")

    monkeypatch.setattr("phlo.security.validation._project_rbac_loader", lambda: _NoPolicy())
    monkeypatch.setattr(
        "phlo.config.project.get_configured_authorization_backend_name", lambda: None
    )
    _setup_project(tmp_path, api=False)
    from phlo.cli.commands.services import preflight as preflight_module

    monkeypatch.setattr(preflight_module, "discover_readiness_capabilities", lambda: None)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(preflight_module.preflight_cmd, ["--production"])
    assert result.exit_code == 0, result.output
    assert "Production readiness: PASS" in result.output
    assert "[         off] audit.key_backend" in result.output
    assert "[     warning] tls.external_endpoint" in result.output
    assert "hardening this project has not turned on" in result.output
