"""Tests for core Phlo configuration.

Covers env-driven settings loading, cache identity within one project root,
and isolation of cached config between different project roots selected by
cwd or environment.
"""

import os
from unittest.mock import patch

import pytest
from pydantic import BaseModel

import phlo
from phlo.config import Settings, _get_config, get_settings, workflow_settings

pytestmark = pytest.mark.core_regression


class TestConfigUnitTests:
    """Unit tests for core configuration loading and caching."""

    def test_config_loads_environment_variables_correctly(self):
        """Test that core settings load environment variables correctly."""
        env_vars = {
            "PHLO_LOG_LEVEL": "DEBUG",
            "PHLO_LOG_FORMAT": "json",
            "PLUGINS_ENABLED": "false",
            "PHLO_ORCHESTRATOR": "custom",
        }

        with patch.dict(os.environ, env_vars, clear=True):
            test_config = Settings()

            assert test_config.phlo_log_level == "DEBUG"
            assert test_config.phlo_log_format == "json"
            assert test_config.plugins_enabled is False
            assert test_config.phlo_orchestrator == "custom"

    def test_config_handles_caching_and_returns_same_instance(self):
        """Test that config handles caching and returns the same instance."""
        env_vars = {
            "PHLO_LOG_LEVEL": "INFO",
            "PLUGINS_ENABLED": "true",
        }

        with patch.dict(os.environ, env_vars, clear=True):
            _get_config.cache_clear()

            config1 = _get_config()
            config2 = _get_config()

            assert config1 is config2
            assert id(config1) == id(config2)


@pytest.mark.parametrize("selection", ["cwd", "env"])
def test_cached_config_isolated_between_project_roots(tmp_path, monkeypatch, selection) -> None:
    """Configuration caches must distinguish projects selected by cwd or env."""
    project_a = tmp_path / "project-a"
    project_b = tmp_path / "project-b"
    for project, level in ((project_a, "INFO"), (project_b, "DEBUG")):
        (project / ".phlo").mkdir(parents=True)
        (project / ".phlo" / ".env.local").write_text(f"PHLO_LOG_LEVEL={level}\n")

    _get_config.cache_clear()
    monkeypatch.delenv("PHLO_LOG_LEVEL", raising=False)
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)

    if selection == "cwd":
        monkeypatch.chdir(project_a)
        first = get_settings()
        monkeypatch.chdir(project_b)
        second = get_settings()
    else:
        monkeypatch.setenv("PHLO_PROJECT_PATH", str(project_a))
        first = get_settings()
        monkeypatch.setenv("PHLO_PROJECT_PATH", str(project_b))
        second = get_settings()

    assert first.phlo_log_level == "INFO"
    assert second.phlo_log_level == "DEBUG"
    assert first is not second
    assert get_settings(project_root=project_a) is first
    assert get_settings(project_root=project_b) is second


class WorkflowSettings(BaseModel):
    endpoint: str
    batch_size: int
    debug: bool = False
    api_token: str


def test_workflow_settings_load_committed_defaults_and_coerces_types(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text(
        """
settings:
  endpoint: https://api.example.test
  batch_size: "250"
  debug: "true"
  api_token: committed-placeholder
"""
    )
    monkeypatch.chdir(tmp_path)

    config = workflow_settings(schema=WorkflowSettings)

    assert config.endpoint == "https://api.example.test"
    assert config.batch_size == 250
    assert config.debug is True
    assert config.api_token == "committed-placeholder"


def test_workflow_settings_local_env_and_os_override_phlo_yaml(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / ".env.local").write_text(
        "API_TOKEN=local-secret\nPHLO_SETTINGS__BATCH_SIZE=500\n"
    )
    (tmp_path / "phlo.yaml").write_text(
        """
settings:
  endpoint: https://api.example.test
  batch_size: 250
  api_token: committed-placeholder
"""
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_SETTINGS__API_TOKEN", "os-secret")

    config = workflow_settings(schema=WorkflowSettings)

    assert config.batch_size == 500
    assert config.api_token == "os-secret"


def test_workflow_settings_reports_missing_required_values(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text(
        """
settings:
  batch_size: 250
  api_token: token
"""
    )
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match="workflow settings missing required value.*endpoint"):
        workflow_settings(schema=WorkflowSettings)


def test_workflow_settings_reads_namespace_defaults_and_overrides(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / ".env.local").write_text("PHLO_SETTINGS__INGEST__API_TOKEN=local\n")
    (tmp_path / "phlo.yaml").write_text(
        """
settings:
  api_token: shared-token
  ingest:
    endpoint: https://ingest.example.test
    batch_size: "100"
    debug: false
workflows:
  ingest:
    settings:
      debug: true
"""
    )
    monkeypatch.chdir(tmp_path)

    config = workflow_settings("ingest", schema=WorkflowSettings)

    assert config.endpoint == "https://ingest.example.test"
    assert config.batch_size == 100
    assert config.debug is True
    assert config.api_token == "local"


def test_top_level_settings_export_is_lazy_helper() -> None:
    assert phlo.settings is workflow_settings


def test_process_settings_preserve_presence_types_and_fresh_reads(tmp_path, monkeypatch) -> None:
    from phlo.config.process import get_process_settings

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo/.env").write_text("PHLO_PROJECT_PATH=dotenv-root\n")
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    assert get_process_settings().phlo_project_path is None
    monkeypatch.setenv("PHLO_PROJECT_PATH", "")
    monkeypatch.setenv("PHLO_AUTH_STATIC_ENABLED", "false")
    monkeypatch.setenv("PHLO_DEV_MODE", "")
    monkeypatch.setenv("PHLO_IDENTITY_AUTHORITY_ENABLED", "true")
    monkeypatch.setenv("PHLO_AUTH_GROUPS", " operators, ,readers ")
    monkeypatch.setenv("PHLO_AUTH_PROXY_TRUSTED_PROXIES", "127.0.0.1, ,::1")
    settings = get_process_settings()
    assert settings.phlo_project_path == ""
    assert settings.phlo_auth_static_enabled is False
    assert settings.phlo_auth_proxy_enabled is None
    assert not settings.phlo_dev_mode
    assert settings.phlo_identity_authority_enabled is False
    assert settings.phlo_auth_groups == ["operators", "readers"]
    assert settings.phlo_auth_proxy_trusted_proxies == ["127.0.0.1", "", "::1"]
    monkeypatch.setenv("PHLO_PROJECT_PATH", "next-root")
    monkeypatch.setenv("PHLO_IDENTITY_AUTHORITY_ENABLED", "1")
    assert get_process_settings().phlo_project_path == "next-root"
    assert get_process_settings().phlo_identity_authority_enabled is True


def test_process_numeric_settings_are_boundary_local_and_keep_integer_syntax(monkeypatch) -> None:
    from phlo.config.process import JwtTimingSettings, RunEvidencePoolSettings, get_process_settings

    monkeypatch.setenv("PHLO_RUN_EVIDENCE_POOL_MAX", "-2")
    assert RunEvidencePoolSettings().max_connections == 1
    monkeypatch.setenv("PHLO_RUN_EVIDENCE_POOL_MAX", "3.0")
    monkeypatch.setenv("PHLO_AUTH_JWT_LEEWAY", "not-an-int")
    assert get_process_settings().phlo_project_path is None
    with pytest.raises(ValueError):
        RunEvidencePoolSettings()
    with pytest.raises(ValueError, match="PHLO_AUTH_JWT_LEEWAY must be an integer"):
        JwtTimingSettings()
    monkeypatch.setenv("PHLO_AUTH_JWT_LEEWAY", " +17 ")
    assert JwtTimingSettings().phlo_auth_jwt_leeway == 17


def test_shared_process_projections_do_not_apply_resolved_aliases_or_defaults(monkeypatch) -> None:
    from phlo.config.process import get_process_settings
    from phlo.config.telemetry import TelemetryProcessSettings

    monkeypatch.delenv("PHLO_ENVIRONMENT", raising=False)
    monkeypatch.setenv("PHLO_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("PHLO_OBSERVE_PRETTY", "true")
    assert get_process_settings().phlo_environment is None
    snapshot = TelemetryProcessSettings.from_environment({})
    assert snapshot.log_level == ""
    assert snapshot.pretty is False
    assert TelemetryProcessSettings().log_level == "DEBUG"
    monkeypatch.setenv("PHLO_ENVIRONMENT", "")
    assert get_process_settings().phlo_environment == ""


def test_only_phlo_environment_says_which_environment_this_is(monkeypatch) -> None:
    """The security checks read PHLO_ENVIRONMENT, so logs must not call it production alone."""
    from phlo.config.settings import Settings

    monkeypatch.delenv("PHLO_ENVIRONMENT", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert Settings().phlo_environment == "dev"
    monkeypatch.setenv("PHLO_ENVIRONMENT", "staging")
    assert Settings().phlo_environment == "staging"


@pytest.mark.parametrize(
    ("own", "runs", "used"),
    [
        (None, None, None),
        (None, "postgres://runs", "postgres://runs"),
        ("postgres://api", "sqlite:///runs", "postgres://api"),
    ],
)
def test_the_api_keeps_its_records_in_its_own_database(
    monkeypatch: pytest.MonkeyPatch, own: str | None, runs: str | None, used: str | None
) -> None:
    """A puddle keeps run evidence in SQLite, which the API's records cannot use."""
    from phlo.config.process import get_process_settings

    for name, value in (("PHLO_API_DB_URL", own), ("PHLO_RUN_EVIDENCE_DB_URL", runs)):
        monkeypatch.delenv(name, raising=False)
        if value:
            monkeypatch.setenv(name, value)
    assert get_process_settings().api_database_url == used


def test_a_shell_variable_with_the_name_of_a_setting_is_not_the_setting(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text("settings:\n  path: incoming/\n  user: loader\n")
    monkeypatch.setenv("USER", "somebody")
    monkeypatch.setenv("PHLO_SETTINGS__USER", "chosen")
    monkeypatch.chdir(tmp_path)

    config = workflow_settings()

    assert (config.path, config.user) == ("incoming/", "chosen")
