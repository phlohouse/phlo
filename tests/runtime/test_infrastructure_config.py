"""Tests for infrastructure configuration.

Exercises the phlo.yaml schema and its loaders: service
overrides, default fallbacks for missing or empty files (invalid YAML
raises), WAP policy loading that fails closed on typos and insecure
remote endpoints, regulated-mode key precedence with deprecation
aliasing, and path-traversal rejection of PHLO_PROJECT_PATH.
"""

from pathlib import Path

import pytest
import yaml

from phlo.config.project import get_enabled_disabled_service_names
from phlo.config_schema import InfrastructureConfig
from phlo.infrastructure import (
    clear_config_cache,
    get_authentication_config,
    get_authentication_provider_config,
    get_capability_defaults_from_config,
    get_project_name_from_config,
    get_regulated_config,
    load_infrastructure_config,
    load_project_config,
    load_wap_config,
)
from phlo.infrastructure.config import ProjectConfigError, get_api_authorization_config
from phlo.security.mode import is_regulated


@pytest.fixture(autouse=True)
def _clear_infra_config_cache():
    """Ensure load_infrastructure_config cache does not leak between tests."""
    clear_config_cache()
    yield
    clear_config_cache()


def _write_phlo_yaml(config_path: Path, config: dict) -> None:
    """Write a phlo.yaml fixture payload."""
    with config_path.open("w") as f:
        yaml.safe_dump(config, f, sort_keys=False)


def test_infrastructure_config_defaults():
    """Test InfrastructureConfig with defaults."""
    config = InfrastructureConfig()

    assert len(config.services) == 0


def test_load_project_config_reads_phlo_yaml_root_keys(tmp_path: Path) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(
        config_path,
        {
            "name": "demo",
            "capabilities": {"defaults": {"table_store": "iceberg"}},
        },
    )

    loaded = load_project_config(tmp_path)

    assert loaded["name"] == "demo"
    assert loaded["capabilities"]["defaults"]["table_store"] == "iceberg"


def test_get_capability_defaults_from_config_reads_defaults_block(tmp_path: Path) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(
        config_path,
        {
            "capabilities": {
                "defaults": {
                    "table_store": "iceberg",
                    "query_engine": "trino",
                }
            }
        },
    )

    defaults = get_capability_defaults_from_config(tmp_path)

    assert defaults == {"table_store": "iceberg", "query_engine": "trino"}


def test_get_api_authorization_config_rejects_non_mapping_service_auth(tmp_path: Path) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(
        config_path,
        {
            "services": {"phlo-api": {"authorization": True}},
            "api": {"authorization": {"mode": "required"}},
        },
    )

    with pytest.raises(ProjectConfigError, match="authorization"):
        get_api_authorization_config(tmp_path)


def test_get_regulated_config_reads_root_boolean(tmp_path: Path) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(config_path, {"regulated": True})

    assert get_regulated_config(tmp_path) is True


def test_get_regulated_config_rejects_non_boolean(tmp_path: Path) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(config_path, {"regulated": "true"})

    with pytest.raises(ProjectConfigError, match="regulated"):
        get_regulated_config(tmp_path)


def test_get_authentication_config_reads_root_mapping(tmp_path: Path) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(
        config_path,
        {
            "authentication": {
                "provider": "proxy",
                "proxy": {"trusted_proxies": ["127.0.0.1/32"]},
            }
        },
    )

    assert get_authentication_config(tmp_path) == {
        "provider": "proxy",
        "proxy": {"trusted_proxies": ["127.0.0.1/32"]},
    }


def test_get_authentication_config_rejects_non_mapping(tmp_path: Path) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(config_path, {"authentication": True})

    with pytest.raises(ProjectConfigError, match="authentication"):
        get_authentication_config(tmp_path)


def test_get_authentication_provider_config_reads_provider(tmp_path: Path) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(config_path, {"authentication": {"provider": "proxy"}})

    assert get_authentication_provider_config(tmp_path) == "proxy"


def test_get_authentication_provider_config_rejects_non_string(tmp_path: Path) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(config_path, {"authentication": {"provider": True}})

    with pytest.raises(ProjectConfigError, match="authentication.provider"):
        get_authentication_provider_config(tmp_path)


def test_is_regulated_reads_phlo_yaml_when_env_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(config_path, {"regulated": True})

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_REGULATED", raising=False)
    clear_config_cache()

    assert is_regulated() is True


@pytest.mark.parametrize("key", ["container_name", "service_name", "host", "internal_host"])
def test_infrastructure_services_takes_the_keys_that_services_takes(tmp_path: Path, key) -> None:
    _write_phlo_yaml(
        tmp_path / "phlo.yaml",
        {"infrastructure": {"services": {"postgres": {"memory": "2g", "enabled": False}}}},
    )
    postgres = load_infrastructure_config(tmp_path).services["postgres"]
    assert (postgres.memory, postgres.enabled) == ("2g", False)

    _write_phlo_yaml(
        tmp_path / "phlo.yaml", {"infrastructure": {"services": {"postgres": {key: "other"}}}}
    )
    clear_config_cache()
    with pytest.raises(ProjectConfigError, match=key):
        load_infrastructure_config(tmp_path)


def test_load_infrastructure_config_missing_file_returns_defaults(tmp_path: Path):
    """Missing phlo.yaml should return default infrastructure config."""
    config = load_infrastructure_config(tmp_path)

    assert config.services == {}


def test_load_wap_config_reads_the_project_policy(tmp_path: Path) -> None:
    """WAP launch selection is an explicit project-level phlo.yaml setting."""
    (tmp_path / "phlo.yaml").write_text(
        """\
wap:
  enabled: true
  job_name: project_asset_job
  repository_location_name: user_code
  repository_name: user_repository
  dagster_url: https://dagster.internal/graphql
""",
        encoding="utf-8",
    )

    config = load_wap_config(tmp_path)

    assert config.enabled is True
    assert config.job_name == "project_asset_job"
    assert config.repository_location_name == "user_code"
    assert config.repository_name == "user_repository"
    assert config.dagster_url == "https://dagster.internal/graphql"
    assert config.requires_access_token is True


def test_load_wap_config_uses_generated_stack_selectors_by_default(tmp_path: Path) -> None:
    """Generated WAP stacks need selectors even when phlo.yaml only enables WAP."""
    (tmp_path / "phlo.yaml").write_text("wap:\n  enabled: true\n", encoding="utf-8")

    config = load_wap_config(tmp_path)

    assert config.repository_location_name == "phlo_dagster.framework.definitions"
    assert config.repository_name == "__repository__"


def test_load_wap_config_fails_closed_for_unknown_keys(tmp_path: Path) -> None:
    """A typo must not silently disable the WAP policy."""
    (tmp_path / "phlo.yaml").write_text(
        """\
wap:
  enabledd: true
""",
        encoding="utf-8",
    )

    with pytest.raises(ProjectConfigError, match=r"wap\.enabledd"):
        load_wap_config(tmp_path)


def test_load_wap_config_rejects_plaintext_remote_endpoint(tmp_path: Path) -> None:
    """A remote WAP endpoint must not downgrade transport security."""
    (tmp_path / "phlo.yaml").write_text(
        """\
wap:
  enabled: true
  dagster_url: http://dagster.internal/graphql
""",
        encoding="utf-8",
    )

    with pytest.raises(ProjectConfigError, match=r"wap\.dagster_url"):
        load_wap_config(tmp_path)


def test_load_wap_config_uses_service_resolution_when_no_remote_url_is_set(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("wap:\n  enabled: true\n", encoding="utf-8")

    config = load_wap_config(tmp_path)

    assert config.enabled is True
    assert config.dagster_url is None
    assert config.requires_access_token is False


def test_load_infrastructure_config_empty_file_returns_defaults(tmp_path: Path):
    """Empty phlo.yaml should return default infrastructure config."""
    config_path = tmp_path / "phlo.yaml"
    config_path.write_text("")

    config = load_infrastructure_config(tmp_path)

    assert config.services == {}


def test_load_infrastructure_config_missing_infrastructure_section_returns_defaults(tmp_path: Path):
    """Config without infrastructure section should return defaults."""
    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(config_path, {"name": "test-project"})

    config = load_infrastructure_config(tmp_path)

    assert config.services == {}


def test_load_infrastructure_config_invalid_yaml_raises(tmp_path: Path):
    """Invalid YAML should be surfaced to the caller."""
    config_path = tmp_path / "phlo.yaml"
    config_path.write_text("infrastructure:\n  services:\n    dagster: [")

    with pytest.raises(ProjectConfigError, match="invalid YAML"):
        load_infrastructure_config(tmp_path)


def test_load_infrastructure_config_invalid_schema_raises(tmp_path: Path):
    """Invalid infrastructure schema should raise ValidationError."""
    _write_phlo_yaml(tmp_path / "phlo.yaml", {"infrastructure": {"container_backend": "lxc"}})

    with pytest.raises(ProjectConfigError, match="container_backend"):
        load_infrastructure_config(tmp_path)


def test_get_project_name_from_config_handles_missing_and_invalid_config(tmp_path: Path):
    """Project name helper should gracefully handle missing/invalid config."""
    assert get_project_name_from_config(tmp_path) is None

    config_path = tmp_path / "phlo.yaml"
    _write_phlo_yaml(config_path, {"name": "test-project"})
    clear_config_cache()
    assert get_project_name_from_config(tmp_path) == "test-project"

    config_path.write_text("name: [")
    clear_config_cache()
    with pytest.raises(ProjectConfigError, match="invalid YAML"):
        get_project_name_from_config(tmp_path)


def test_clear_config_cache_refreshes_updated_file_contents(tmp_path: Path):
    """clear_config_cache should force a reload after file changes."""
    config_path = tmp_path / "phlo.yaml"

    _write_phlo_yaml(config_path, {"infrastructure": {"memory_limits": True}})
    first_config = load_infrastructure_config(tmp_path)
    assert first_config.memory_limits is True

    _write_phlo_yaml(config_path, {"infrastructure": {"memory_limits": False}})
    assert load_infrastructure_config(tmp_path) is first_config

    clear_config_cache()
    assert load_infrastructure_config(tmp_path).memory_limits is False


def test_phlo_project_path_rejects_path_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PHLO_PROJECT_PATH with '..' sequences should be rejected (issue #339)."""
    bad_path = tmp_path / ".." / "etc"
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(bad_path))

    with pytest.raises(ValueError, match="path traversal"):
        from phlo.infrastructure.config import _default_project_root

        _default_project_root()


def test_phlo_project_path_allows_explicit_absolute_path_outside_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PHLO_PROJECT_PATH should honor explicit absolute paths for child processes and CI."""
    project_root = tmp_path / "external-project"
    project_root.mkdir()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(project_root))

    from phlo.infrastructure.config import _default_project_root

    assert _default_project_root() == project_root.resolve()


def test_get_regulated_config_rejects_removed_regulated_mode_key(tmp_path: Path) -> None:
    """A removed regulated_mode key must fail closed instead of disabling regulated mode."""
    _write_phlo_yaml(tmp_path / "phlo.yaml", {"regulated_mode": True})

    with pytest.raises(ValueError, match="rename the removed regulated_mode key to regulated"):
        get_regulated_config(tmp_path)


@pytest.mark.parametrize(
    "override",
    [
        {"image": "alpine"},
        {"type": "installed", "build": {"context": "."}},
        {"type": "inline"},
        {"type": "unknown", "image": "alpine"},
    ],
)
def test_service_override_invalid_states_fail_at_project_boundary(tmp_path: Path, override) -> None:
    _write_phlo_yaml(tmp_path / "phlo.yaml", {"services": {"worker": override}})
    with pytest.raises(ProjectConfigError, match="services"):
        load_project_config(tmp_path)


def test_project_queries_share_one_validated_parse(tmp_path: Path, monkeypatch) -> None:
    from phlo.config import project
    from phlo.config_schema import InlineServiceOverride, InstalledServiceOverride
    from phlo.infrastructure.config import load_project_model

    _write_phlo_yaml(
        tmp_path / "phlo.yaml",
        {
            "name": "typed-project",
            "services": {
                "api": {"enabled": False},
                "worker": {"type": "inline", "image": "alpine"},
            },
            "capabilities": {"defaults": {"query_engine": "trino"}},
            "provider_extension": {"opaque": [1, 2]},
        },
    )
    reads = []
    original = project.read_project_document

    def read(root):
        reads.append(root)
        return original(root)

    monkeypatch.setattr(project, "read_project_document", read)
    model = load_project_model(tmp_path)
    assert isinstance(model.services.overrides["api"], InstalledServiceOverride)
    assert isinstance(model.services.overrides["worker"], InlineServiceOverride)
    assert get_project_name_from_config(tmp_path) == "typed-project"
    assert get_capability_defaults_from_config(tmp_path) == {"query_engine": "trino"}
    legacy = load_project_config(tmp_path)
    assert legacy["services"]["api"] == {"enabled": False}
    assert legacy["provider_extension"] == {"opaque": [1, 2]}
    assert len(reads) == 1


def test_a_service_that_infrastructure_turns_off_is_off() -> None:
    config = {
        "services": {"trino": {"enabled": True}, "nessie": {"enabled": True}},
        "infrastructure": {"services": {"trino": {"enabled": False}, "nessie": {"port": 1}}},
    }

    assert get_enabled_disabled_service_names(config) == ({"nessie"}, {"trino"})


def test_authorization_under_infrastructure_wins(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text(
        "services:\n  phlo-api:\n    authorization: {mode: required}\n"
        "infrastructure:\n  services:\n    phlo-api:\n      authorization: {mode: optional}\n"
    )

    found = get_api_authorization_config(tmp_path)

    assert found is not None
    assert found.mode == "optional"
