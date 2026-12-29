"""Tests for "phlo services init" and Compose generation.

Covers credential validation, dev versus production profile boundaries, environment
file generation with secret preservation, and service selection by default and profile.
"""

from __future__ import annotations

import os
import re
from typing import cast

import click
import pytest
import yaml
from click.testing import CliRunner
from pydantic import ValidationError

from phlo.cli.commands.services.utils import detect_phlo_source_path
from phlo.cli.infrastructure.selection import select_services_to_install
from phlo.config.env import parse_project_env_file
from phlo.config.layout import env_secrets_path
from phlo.config_schema import ServiceOverride
from phlo.infrastructure import container_backend as container_backend_module
from phlo.plugins.compose import generator as generator_module
from phlo.plugins.compose.env import generate_env, generate_env_local
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.discovery import ServiceDefinition, ServiceDiscovery
from tests.support import FakeDiscovery, _service

pytestmark = pytest.mark.usefixtures("installed_once")

# phlo_dev services must deliver credentials through secret_env.
_PHLO_DEV_COMPOSE = {"entrypoint": ["/entrypoint.sh"]}
_PHLO_DEV_SECRET_ENV = {"variables": {"PHLO_TEST_SECRET": "${PHLO_TEST_SECRET:-}"}}


def test_production_credentials_reject_default_and_reused_passwords_by_default() -> None:
    from phlo.cli.commands.services.init import _validate_production_credentials

    with pytest.raises(click.ClickException, match="POSTGRES_PASSWORD"):
        _validate_production_credentials(
            {},
            {"POSTGRES_PASSWORD": "phlo", "MINIO_ROOT_PASSWORD": "independent-secret"},
        )
    with pytest.raises(click.ClickException, match="MINIO_ROOT_PASSWORD, POSTGRES_PASSWORD"):
        _validate_production_credentials(
            {}, {"POSTGRES_PASSWORD": "same-secret", "MINIO_ROOT_PASSWORD": "same-secret"}
        )


def test_production_credentials_accept_default_usernames_and_generated_passwords() -> None:
    from phlo.cli.commands.services.init import _validate_production_credentials

    _validate_production_credentials({}, {})
    _validate_production_credentials({"POSTGRES_USER": "phlo", "MINIO_ROOT_USER": "minio"}, {})


def test_allow_default_credentials_downgrades_the_refusal_to_a_warning(capsys) -> None:
    from phlo.cli.commands.services.init import _validate_production_credentials

    accepted = _validate_production_credentials(
        {},
        {"POSTGRES_PASSWORD": "phlo", "MINIO_ROOT_PASSWORD": "minio123"},
        allow_default_credentials=True,
    )

    assert accepted is True
    err = capsys.readouterr().err
    assert "Warning:" in err
    assert "MINIO_ROOT_PASSWORD, POSTGRES_PASSWORD" in err


def test_services_init_production_refuses_default_passwords_unless_allowed(
    tmp_path, monkeypatch
) -> None:
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(
        "name: demo\nenv:\n  POSTGRES_PASSWORD: phlo\n  MINIO_ROOT_PASSWORD: minio123\n"
    )
    refused = CliRunner().invoke(init_cmd, ["--production", "--no-dev", "--allow-insecure"])
    assert refused.exit_code != 0
    assert "--allow-default-credentials" in refused.output
    assert not (tmp_path / ".phlo" / "docker-compose.yml").exists()

    allowed = CliRunner().invoke(
        init_cmd, ["--production", "--no-dev", "--allow-insecure", "--allow-default-credentials"]
    )
    assert allowed.exit_code == 0, allowed.output
    assert "Warning: Production credentials" in allowed.output
    secrets = env_secrets_path(tmp_path / ".phlo").read_text()
    assert "POSTGRES_PASSWORD=phlo" in secrets.splitlines()
    # The choice is recorded where the production readiness check reads it.
    from phlo.security.production_preflight import load_effective_environment

    effective = load_effective_environment(tmp_path / ".phlo", tmp_path)
    assert effective.get("PHLO_ALLOW_DEFAULT_CREDENTIALS") == "true"


@pytest.mark.parametrize(
    ("env_values", "expected_openid"),
    (
        ({}, {}),
        ({"MINIO_OIDC_CONFIG_URL": ""}, {}),
        ({"MINIO_OIDC_CONFIG_URL": "   \t"}, {}),
        ({"MINIO_OIDC_CONFIG_URL": '""'}, {}),
        ({"MINIO_OIDC_CONFIG_URL": "''"}, {}),
        (
            {"MINIO_OIDC_CONFIG_URL": "https://identity.example/.well-known/openid-configuration"},
            {
                "MINIO_IDENTITY_OPENID_CONFIG_URL": "${MINIO_OIDC_CONFIG_URL}",
                "MINIO_IDENTITY_OPENID_CLIENT_ID": "${MINIO_OIDC_CLIENT_ID:-}",
                "MINIO_IDENTITY_OPENID_CLAIM_NAME": "${MINIO_OIDC_CLAIM_NAME:-policy}",
                "MINIO_IDENTITY_OPENID_SCOPES": "${MINIO_OIDC_SCOPES:-openid}",
            },
        ),
    ),
)
def test_minio_compose_only_includes_openid_settings_with_a_discovery_url(
    tmp_path, env_values, expected_openid
) -> None:
    discovery = ServiceDiscovery()
    minio = discovery.get_service("minio")

    assert minio is not None
    rendered = yaml.safe_load(
        ComposeGenerator(discovery).generate_compose(
            [minio], output_dir=tmp_path, env_values=env_values
        )
    )
    environment = rendered["services"]["minio"]["environment"]

    assert {
        key: value for key, value in environment.items() if key.startswith("MINIO_IDENTITY_OPENID_")
    } == expected_openid
    # MinIO starts OpenID as soon as it sees a client secret, so the secret
    # travels in the secret_env file only alongside a discovery URL.
    assert (
        "MINIO_IDENTITY_OPENID_CLIENT_SECRET=${MINIO_OIDC_CLIENT_SECRET:-}\n"
        in (rendered["configs"]["minio-secret-env"]["content"])
    ) is bool(expected_openid)


@pytest.mark.parametrize(
    ("switch", "delivered"),
    (("off", False), ("OFF", False), ("false", False), ("", False), ("on", True), ("true", True)),
)
def test_minio_gets_its_encryption_key_only_with_auto_encryption_on(
    tmp_path, switch, delivered
) -> None:
    # MinIO encrypts its own configuration as soon as it has a key, so the key
    # must not reach a stack that has not turned encryption on.
    discovery = ServiceDiscovery()
    minio = discovery.get_service("minio")
    assert minio is not None
    rendered = yaml.safe_load(
        ComposeGenerator(discovery).generate_compose(
            [minio], output_dir=tmp_path, env_values={"MINIO_AUTO_ENCRYPTION": switch}
        )
    )
    content = rendered["configs"]["minio-secret-env"]["content"]
    assert ("MINIO_KMS_SECRET_KEY=${MINIO_KMS_SECRET_KEY:-}\n" in content) is delivered


def test_minio_encryption_key_is_generated_in_the_shape_minio_reads() -> None:
    import base64

    from phlo.plugins.compose.env import missing_generated_secrets

    minio = ServiceDiscovery().get_service("minio")
    assert minio is not None
    key = missing_generated_secrets([minio], {})["MINIO_KMS_SECRET_KEY"]
    name, _, material = key.partition(":")
    assert name == "phlo-minio-key"
    assert len(base64.b64decode(material, validate=True)) == 32
    assert key != missing_generated_secrets([minio], {})["MINIO_KMS_SECRET_KEY"]
    # A key the project already has is kept.
    assert "MINIO_KMS_SECRET_KEY" not in missing_generated_secrets(
        [minio], {"MINIO_KMS_SECRET_KEY": key}
    )


@pytest.mark.parametrize("quoted_empty", ('""', "''"))
def test_compose_omits_optional_environment_values_set_to_windows_quoted_empty(
    tmp_path, quoted_empty
) -> None:
    discovery = ServiceDiscovery()
    services = [
        service
        for name in ("minio", "dagster", "clickstack")
        if (service := discovery.get_service(name)) is not None
    ]

    rendered = yaml.safe_load(
        ComposeGenerator(discovery).generate_compose(
            services,
            output_dir=tmp_path,
            env_values={
                "MINIO_SERVER_URL": quoted_empty,
                "MINIO_LDAP_SERVER": quoted_empty,
                "MINIO_LDAP_BIND_DN": quoted_empty,
                "MINIO_LDAP_BIND_PASSWORD": quoted_empty,
                "MINIO_LDAP_USER_BASE_DN": quoted_empty,
                "MINIO_LDAP_USER_FILTER": quoted_empty,
                "MINIO_AUDIT_ENDPOINT": quoted_empty,
                "PHLO_DAGSTER_OIDC_ISSUER": quoted_empty,
                "PHLO_DAGSTER_OIDC_AUDIENCE": quoted_empty,
                "PHLO_DAGSTER_OIDC_JWKS_URL": quoted_empty,
                "PHLO_DAGSTER_OIDC_CA_FILE": quoted_empty,
                "CLICKSTACK_QUERY_URL": quoted_empty,
            },
        )
    )

    minio_environment = rendered["services"]["minio"]["environment"]
    assert not {
        "MINIO_SERVER_URL",
        "MINIO_IDENTITY_LDAP_SERVER_ADDR",
        "MINIO_IDENTITY_LDAP_LOOKUP_BIND_DN",
        "MINIO_IDENTITY_LDAP_LOOKUP_BIND_PASSWORD",
        "MINIO_IDENTITY_LDAP_USER_DN_SEARCH_BASE_DN",
        "MINIO_IDENTITY_LDAP_USER_DN_SEARCH_FILTER",
        "MINIO_AUDIT_WEBHOOK_ENDPOINT",
    }.intersection(minio_environment)

    dagster_environment = rendered["services"]["dagster"]["environment"]
    assert not {
        "PHLO_DAGSTER_OIDC_ISSUER",
        "PHLO_DAGSTER_OIDC_AUDIENCE",
        "PHLO_DAGSTER_OIDC_JWKS_URL",
        "PHLO_DAGSTER_OIDC_CA_FILE",
    }.intersection(dagster_environment)

    clickstack_environment = rendered["services"]["clickstack"]["environment"]
    assert "CLICKSTACK_QUERY_URL" not in clickstack_environment


def test_conditional_environment_creates_an_absent_environment(tmp_path) -> None:
    service = ServiceDefinition(
        name="conditional",
        description="conditional",
        category="core",
        default=True,
        compose={
            "conditional_environment": {
                "ENABLE_CONDITIONAL": {"CONDITIONAL_VALUE": "enabled"},
            }
        },
    )

    data = yaml.safe_load(
        ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery())).generate_compose(
            [service], output_dir=tmp_path, env_values={"ENABLE_CONDITIONAL": "true"}
        )
    )

    assert data["services"]["conditional"]["environment"] == {"CONDITIONAL_VALUE": "enabled"}


def test_image_services_use_exact_upstream_image_without_fake_wrapper(tmp_path) -> None:
    service = _service("postgres", default=True)
    service.image = "postgres:18-alpine"
    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery({service.name: service})))

    data = yaml.safe_load(generator.generate_compose([service], output_dir=tmp_path))
    copied = generator.copy_service_files([service], tmp_path)

    assert data["services"]["postgres"]["image"] == "postgres:18-alpine"
    assert "build" not in data["services"]["postgres"]
    assert copied == []
    assert not (tmp_path / "images" / "postgres" / "Dockerfile").exists()


def test_conditional_environment_supports_list_environment_and_user_overrides(tmp_path) -> None:
    service = ServiceDefinition(
        name="conditional",
        description="conditional",
        category="core",
        default=True,
        compose={
            "environment": ["EXISTING=value"],
            "conditional_environment": {
                "ENABLE_CONDITIONAL": {
                    "CONDITIONAL_VALUE": "enabled",
                    "OVERRIDDEN_VALUE": "package",
                },
            },
        },
    )

    data = yaml.safe_load(
        ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery())).generate_compose(
            [service],
            output_dir=tmp_path,
            env_values={"ENABLE_CONDITIONAL": "true"},
            user_overrides={"conditional": {"environment": {"OVERRIDDEN_VALUE": "user"}}},
        )
    )

    assert data["services"]["conditional"]["environment"] == {
        "EXISTING": "value",
        "CONDITIONAL_VALUE": "enabled",
        "OVERRIDDEN_VALUE": "user",
    }


def test_conditional_environment_list_is_not_mutated_between_renders(tmp_path) -> None:
    service = ServiceDefinition(
        name="conditional",
        description="conditional",
        category="core",
        default=True,
        compose={
            "environment": ["EXISTING=value"],
            "conditional_environment": {
                "ENABLE_CONDITIONAL": {"CONDITIONAL_VALUE": "enabled"},
            },
        },
    )
    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))

    # Render the same definition three times (enabled -> disabled -> enabled):
    # if the generator mutated the shared compose list, leakage would surface
    # in one of the later passes.
    enabled = yaml.safe_load(
        generator.generate_compose(
            [service], output_dir=tmp_path, env_values={"ENABLE_CONDITIONAL": "true"}
        )
    )
    disabled = yaml.safe_load(generator.generate_compose([service], output_dir=tmp_path))
    enabled_again = yaml.safe_load(
        generator.generate_compose(
            [service], output_dir=tmp_path, env_values={"ENABLE_CONDITIONAL": "true"}
        )
    )

    assert service.compose["environment"] == ["EXISTING=value"]
    assert enabled["services"]["conditional"]["environment"] == [
        "EXISTING=value",
        "CONDITIONAL_VALUE=enabled",
    ]
    assert disabled["services"]["conditional"]["environment"] == ["EXISTING=value"]
    assert enabled_again["services"]["conditional"]["environment"] == [
        "EXISTING=value",
        "CONDITIONAL_VALUE=enabled",
    ]


def test_service_override_renders_valid_extra_hosts_and_rejects_blank_mappings(tmp_path) -> None:
    """A service can reach a host-only dependency through Compose host-gateway mapping."""
    service = _service("dagster", default=True)
    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery({service.name: service})))

    rendered = yaml.safe_load(
        generator.generate_compose(
            [service],
            output_dir=tmp_path,
            user_overrides={"dagster": {"extra_hosts": ["host.docker.internal:host-gateway"]}},
        )
    )

    assert rendered["services"]["dagster"]["extra_hosts"] == ["host.docker.internal:host-gateway"]
    with pytest.raises(ValidationError, match="extra_hosts mappings must be non-empty"):
        ServiceOverride(extra_hosts=["  "])
    with pytest.raises(ValidationError, match="extra_hosts mappings must be non-empty"):
        generator.generate_compose(
            [service],
            output_dir=tmp_path,
            user_overrides={"dagster": {"extra_hosts": ["  "]}},
        )
    assert (
        "extra_hosts"
        not in yaml.safe_load(generator.generate_compose([service], output_dir=tmp_path))[
            "services"
        ]["dagster"]
    )


def test_infrastructure_service_overrides_are_used_for_compose_generation() -> None:
    """The documented infrastructure.services path reaches the Compose generator."""
    from phlo.cli.commands.services.init import _get_service_overrides

    overrides = _get_service_overrides(
        {
            "services": {"dagster": {"environment": {"LEGACY": "true"}}},
            "infrastructure": {
                "services": {
                    "dagster": {
                        "extra_hosts": ["host.docker.internal:host-gateway"],
                    }
                }
            },
        }
    )

    assert overrides == {
        "dagster": {
            "environment": {"LEGACY": "true"},
            "extra_hosts": ["host.docker.internal:host-gateway"],
        }
    }


def test_nessie_compose_uses_project_warehouse_location(tmp_path) -> None:
    discovery = ServiceDiscovery()
    nessie = discovery.get_service("nessie")

    assert nessie is not None
    generator = ComposeGenerator(discovery)
    rendered = yaml.safe_load(generator.generate_compose([nessie], output_dir=tmp_path))
    environment = rendered["services"]["nessie"]["environment"]
    env = generator.generate_env(
        [nessie], env_overrides={"ICEBERG_WAREHOUSE_PATH": "s3://other-lake/warehouse"}
    )

    assert environment["nessie.catalog.warehouses.warehouse.location"] == (
        "${ICEBERG_WAREHOUSE_PATH:-s3://lake/warehouse}"
    )
    assert "ICEBERG_WAREHOUSE_PATH=s3://other-lake/warehouse" in env


def test_services_init_production_selects_the_secure_compose_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    postgres = _service("postgres", default=True)
    discovery = FakeDiscovery({postgres.name: postgres}, default_names=(postgres.name,))
    captured: dict[str, object] = {}

    class FakeComposer:
        def __init__(self, _discovery, host_identity=None) -> None:
            pass

        def generate_compose(self, _services, _output_dir, **kwargs) -> str:
            captured.update(kwargs)
            return "services: {}\n"

        def generate_env(self, _services, env_overrides=None) -> str:
            captured["env_overrides"] = env_overrides
            return ""

        def generate_env_local(self, _services, **_kwargs) -> str:
            return ""

        def generate_gitignore(self, _services) -> str:
            return ""

        def copy_service_files(self, _services, _output_dir) -> list[str]:
            return []

    (tmp_path / "phlo.yaml").write_text(
        "env:\n  POSTGRES_USER: lakehouse\n  MINIO_ROOT_USER: object-admin\n"
    )
    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: discovery)
    monkeypatch.setattr(init_module, "ComposeGenerator", FakeComposer)

    result = CliRunner().invoke(init_module.init_cmd, ["--production"])

    assert result.exit_code == 0, result.output
    assert captured["deployment_profile"] == "production"
    assert captured["dev_mode"] is False
    assert captured["env_overrides"] == {
        "POSTGRES_USER": "lakehouse",
        "MINIO_ROOT_USER": "object-admin",
        "PHLO_ENVIRONMENT": "production",
    }


def test_select_services_to_install_respects_enabled_disabled_and_profiles() -> None:
    postgres = _service("postgres", default=True)
    minio = _service("minio", default=True)
    prometheus = _service("prometheus", profile="observability")
    grafana = _service("grafana", profile="observability")

    all_services = {s.name: s for s in [postgres, minio, prometheus, grafana]}
    default_services = [postgres, minio]

    services_to_install = select_services_to_install(
        all_services=all_services,
        default_services=default_services,
        enabled_names=["prometheus"],
        disabled_names=["minio"],
    )

    assert [s.name for s in services_to_install] == ["postgres", "prometheus", "grafana"]


def test_detect_phlo_source_path_finds_sibling_phlo_repo(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    phlo_repo = tmp_path / "phlo"
    package_dir = phlo_repo / "src" / "phlo"
    package_dir.mkdir(parents=True)
    (package_dir / "__init__.py").write_text("")

    project_dir = tmp_path / "pokemon-lakehouse"
    project_dir.mkdir()

    monkeypatch.chdir(project_dir)
    monkeypatch.delenv("PHLO_DEV_SOURCE", raising=False)

    detected = detect_phlo_source_path()
    expected = os.path.relpath(package_dir, project_dir / ".phlo")
    assert detected == expected


def test_detect_phlo_source_path_accepts_repo_root_in_env_var(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    phlo_repo = tmp_path / "phlo"
    package_dir = phlo_repo / "src" / "phlo"
    package_dir.mkdir(parents=True)
    (package_dir / "__init__.py").write_text("")

    project_dir = tmp_path / "pokemon-lakehouse"
    project_dir.mkdir()

    monkeypatch.chdir(project_dir)
    monkeypatch.setenv("PHLO_DEV_SOURCE", str(phlo_repo))

    detected = detect_phlo_source_path()
    expected = os.path.relpath(package_dir, project_dir / ".phlo")
    assert detected == expected


def test_compose_generator_injects_phlo_dev_mounts(tmp_path) -> None:
    class MinimalFakeDiscovery(FakeDiscovery):
        def resolve_dependencies(
            self, services: list[ServiceDefinition]
        ) -> list[ServiceDefinition]:
            return services

    service = ServiceDefinition(
        name="dagster",
        description="dagster",
        category="orchestration",
        default=True,
        phlo_dev=True,
        compose=dict(_PHLO_DEV_COMPOSE),
        secret_env=_PHLO_DEV_SECRET_ENV,
    )
    generator = ComposeGenerator(cast(ServiceDiscovery, MinimalFakeDiscovery()))
    compose = yaml.safe_load(
        generator.generate_compose(
            services=[service],
            output_dir=tmp_path,
            dev_mode=True,
            phlo_src_path="../phlo/src/phlo",
        )
    )

    dagster = compose["services"]["dagster"]
    assert "../phlo/src/phlo/../..:/opt/phlo-dev:rw" in dagster["volumes"]
    assert dagster["environment"]["PHLO_DEV_MODE"] == "true"


def test_compose_generator_attaches_only_shared_env_files_to_phlo_services(tmp_path) -> None:
    service = ServiceDefinition(
        name="dagster",
        description="dagster",
        category="orchestration",
        default=True,
        phlo_dev=True,
        compose=dict(_PHLO_DEV_COMPOSE),
        secret_env=_PHLO_DEV_SECRET_ENV,
    )
    (tmp_path / ".gitignore").write_text("# Phlo shared layout v1\n")
    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))

    compose = yaml.safe_load(generator.generate_compose(services=[service], output_dir=tmp_path))

    dagster = compose["services"]["dagster"]
    assert dagster["env_file"] == ["overrides/.env"]
    assert dagster["secrets"] == [
        {
            "source": "phlo-project-secrets",
            "target": "/run/secrets/phlo-project-secrets.env",
            "uid": "0",
            "gid": "0",
            "mode": 0o400,
        }
    ]
    assert compose["secrets"]["phlo-project-secrets"] == {"environment": "PHLO_PROJECT_SECRETS"}
    (tmp_path / ".env.local").write_text("PHLO_SOURCE_MODE=fake\n")
    with pytest.raises(ValueError, match=r"\(\.env\.local\) were removed.*phlo services migrate"):
        generator.generate_compose(services=[service], output_dir=tmp_path)


def test_compose_generator_dev_mode_builds_phlo_services_from_source(tmp_path) -> None:
    """Dev stacks must not start an incomplete published Dagster image."""
    service = ServiceDefinition(
        name="dagster",
        description="dagster",
        category="orchestration",
        default=True,
        phlo_dev=True,
        image="ghcr.io/phlohouse/phlo-dagster:0.6.0",
        build={"context": ".", "dockerfile": "dagster/Dockerfile"},
        compose=dict(_PHLO_DEV_COMPOSE),
        secret_env=_PHLO_DEV_SECRET_ENV,
    )

    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))
    compose = yaml.safe_load(
        generator.generate_compose(
            services=[service],
            output_dir=tmp_path,
            dev_mode=True,
            phlo_src_path="../phlo/src/phlo",
        )
    )

    assert "image" not in compose["services"]["dagster"]
    assert compose["services"]["dagster"]["build"]["dockerfile"] == "dagster/Dockerfile"


def test_an_image_that_asks_learns_it_is_built_for_a_dev_stack(tmp_path) -> None:
    """A Dockerfile declaring PHLO_DEV_MODE gets "true" in dev stacks and nothing otherwise."""
    args = {"PHLO_DEV_MODE": "", "KEEP": "1"}
    service = ServiceDefinition(
        name="phlo-api",
        description="api",
        category="api",
        default=True,
        phlo_dev=True,
        build={"context": ".", "dockerfile": "phlo-api/Dockerfile", "args": args},
        compose=dict(_PHLO_DEV_COMPOSE),
        secret_env=_PHLO_DEV_SECRET_ENV,
    )
    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))

    def build_args(**dev: object) -> dict:
        compose = yaml.safe_load(
            generator.generate_compose(services=[service], output_dir=tmp_path, **dev)
        )
        return compose["services"]["phlo-api"]["build"]["args"]

    assert build_args(dev_mode=True, phlo_src_path="../phlo/src/phlo") == {
        "PHLO_DEV_MODE": "true",
        "KEEP": "1",
    }
    assert build_args() == {"PHLO_DEV_MODE": "", "KEEP": "1"}
    # The service definition itself is left as declared.
    assert args == {"PHLO_DEV_MODE": "", "KEEP": "1"}


@pytest.fixture(autouse=True)
def _rootful_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep host-identity tests independent of the machine's container engine."""
    monkeypatch.setattr(
        container_backend_module,
        "container_host_identity",
        lambda backend_name: (os.getuid(), os.getgid()),
    )


@pytest.mark.parametrize("service_name", ["dagster", "dagster-daemon"])
@pytest.mark.parametrize(
    ("host_platform", "expected_user", "expected_environment"),
    [
        (
            "Linux",
            None,
            {"HOME": "/opt/dagster", "PHLO_RUNTIME_UID": "1234", "PHLO_RUNTIME_GID": "2345"},
        ),
        ("Darwin", None, {}),
        ("Windows", None, {}),
    ],
)
def test_compose_generator_sets_host_user_for_project_writing_services(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    service_name: str,
    host_platform: str,
    expected_user: str | None,
    expected_environment: dict[str, str],
) -> None:
    monkeypatch.setattr(generator_module.platform, "system", lambda: host_platform)
    monkeypatch.setattr(generator_module.os, "getuid", lambda: 1234, raising=False)
    monkeypatch.setattr(generator_module.os, "getgid", lambda: 2345, raising=False)

    service = ServiceDefinition(
        name=service_name,
        description=service_name,
        category="orchestration",
        default=True,
        compose={"user": "root"},
        host_identity={"home": "/opt/dagster"},
    )
    unrelated = ServiceDefinition(
        name="trino",
        description="trino",
        category="query",
        default=True,
        compose={"user": "root"},
    )

    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))
    data = yaml.safe_load(
        generator.generate_compose(
            services=[service, unrelated],
            output_dir=tmp_path,
        )
    )

    assert data["services"][service_name].get("user") == expected_user
    environment = data["services"][service_name].get("environment", {})
    for key, value in expected_environment.items():
        assert environment.get(key) == value
    assert data["services"]["trino"]["user"] == "root"


@pytest.mark.parametrize(
    ("host_platform", "expected_user"),
    [
        ("Linux", "1234:2345"),
        ("Darwin", None),
        ("Windows", None),
    ],
)
def test_compose_generator_runs_phlo_api_as_host_user_on_linux(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    host_platform: str,
    expected_user: str | None,
) -> None:
    monkeypatch.setattr(generator_module.platform, "system", lambda: host_platform)
    monkeypatch.setattr(generator_module.os, "getuid", lambda: 1234, raising=False)
    monkeypatch.setattr(generator_module.os, "getgid", lambda: 2345, raising=False)

    service = ServiceDefinition(
        name="phlo-api",
        description="phlo-api",
        category="api",
        default=False,
        phlo_dev=True,
        image="ghcr.io/phlohouse/phlo-api:0.14.0",
        compose=dict(_PHLO_DEV_COMPOSE),
        secret_env=_PHLO_DEV_SECRET_ENV,
    )

    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))
    data = yaml.safe_load(
        generator.generate_compose(
            services=[service],
            output_dir=tmp_path,
        )
    )

    # The API reads host-owned mode-0600 secrets (.phlo/.env, .phlo/.env.local)
    # from the read-only project mount, so on Linux it runs as the host user.
    assert data["services"]["phlo-api"].get("user") == expected_user


def test_compose_generator_maps_host_user_to_container_root_under_rootless_docker(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setattr(generator_module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(generator_module.os, "getuid", lambda: 1234, raising=False)
    monkeypatch.setattr(generator_module.os, "getgid", lambda: 2345, raising=False)
    services = [
        ServiceDefinition(
            name=name,
            description=name,
            category="orchestration",
            default=True,
            compose={"environment": {"EXISTING": "value"}},
            host_identity={"home": "/opt/dagster"} if name == "dagster" else {},
        )
        for name in ("dagster", "phlo-api")
    ]

    # The selected rootless backend reports container root as the file owner.
    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()), host_identity=(0, 0))
    data = yaml.safe_load(generator.generate_compose(services, output_dir=tmp_path))

    # Rootless Docker runs container root as the invoking host user; UID 1234
    # inside the container would be an unrelated subordinate user.
    environment = data["services"]["dagster"]["environment"]
    assert (environment["PHLO_RUNTIME_UID"], environment["PHLO_RUNTIME_GID"]) == ("0", "0")
    assert data["services"]["phlo-api"]["user"] == "0:0"


def test_compose_generator_adds_home_to_list_environment_on_linux(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setattr(generator_module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(generator_module.os, "getuid", lambda: 1234, raising=False)
    monkeypatch.setattr(generator_module.os, "getgid", lambda: 2345, raising=False)
    service = ServiceDefinition(
        name="dagster",
        description="dagster",
        category="orchestration",
        default=True,
        compose={"environment": ["EXISTING=value"]},
        host_identity={"home": "/opt/dagster"},
    )

    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))
    data = yaml.safe_load(generator.generate_compose([service], output_dir=tmp_path))

    assert data["services"]["dagster"]["environment"] == [
        "EXISTING=value",
        "HOME=/opt/dagster",
        "PHLO_RUNTIME_UID=1234",
        "PHLO_RUNTIME_GID=2345",
    ]


def test_compose_generator_passthrough_compose_keys(tmp_path) -> None:
    class MinimalFakeDiscovery(FakeDiscovery):
        def resolve_dependencies(
            self, services: list[ServiceDefinition]
        ) -> list[ServiceDefinition]:
            return services

    service = ServiceDefinition(
        name="trino",
        description="trino",
        category="query",
        default=True,
        compose={
            "mem_limit": "3g",
            "cpus": "2.0",
            "ulimits": {"nofile": {"soft": 16384, "hard": 16384}},
        },
    )

    generator = ComposeGenerator(cast(ServiceDiscovery, MinimalFakeDiscovery()))
    compose_yaml = generator.generate_compose(
        services=[service],
        output_dir=tmp_path,
    )

    data = yaml.safe_load(compose_yaml)
    trino = data["services"]["trino"]
    assert trino["mem_limit"] == "3g"
    assert trino["cpus"] == "2.0"
    assert trino["ulimits"] == {"nofile": {"soft": 16384, "hard": 16384}}


def test_compose_generator_production_profile_hides_core_host_ports_and_requires_credentials(
    tmp_path,
) -> None:
    class MinimalFakeDiscovery(FakeDiscovery):
        def resolve_dependencies(
            self, services: list[ServiceDefinition]
        ) -> list[ServiceDefinition]:
            return services

    services = [
        ServiceDefinition(
            name=name,
            description=name,
            category="core",
            default=True,
            compose={
                "ports": ["10000:5432"],
                "environment": {
                    "POSTGRES_USER": "${POSTGRES_USER:-phlo}",
                    "POSTGRES_PASSWORD": "${POSTGRES_PASSWORD:-phlo}",
                    "MINIO_ROOT_USER": "${MINIO_ROOT_USER:-minio}",
                    "MINIO_ROOT_PASSWORD": "${MINIO_ROOT_PASSWORD:-minio123}",
                },
            },
            # What a service says of itself, whatever its name.
            internal=name in ("postgres", "vault"),
        )
        for name in ("postgres", "vault", "dagster", "phlo-api", "observatory")
    ]

    generator = ComposeGenerator(cast(ServiceDiscovery, MinimalFakeDiscovery()))
    data = yaml.safe_load(
        generator.generate_compose(
            services=services,
            output_dir=tmp_path,
            deployment_profile="production",
        )
    )

    for name in ("postgres", "vault", "phlo-api", "observatory"):
        assert "ports" not in data["services"][name]
        environment = data["services"][name]["environment"]
        assert (
            environment["POSTGRES_USER"]
            == "${POSTGRES_USER:?phlo production requires POSTGRES_USER}"
        )
        assert environment["POSTGRES_PASSWORD"] == (
            "${POSTGRES_PASSWORD:?phlo production requires POSTGRES_PASSWORD}"
        )
        assert (
            environment["MINIO_ROOT_USER"]
            == "${MINIO_ROOT_USER:?phlo production requires MINIO_ROOT_USER}"
        )
        assert environment["MINIO_ROOT_PASSWORD"] == (
            "${MINIO_ROOT_PASSWORD:?phlo production requires MINIO_ROOT_PASSWORD}"
        )

    assert data["services"]["dagster"]["ports"] == ["127.0.0.1:10000:5432"]


def test_every_store_of_phlo_stays_inside_a_production_stack() -> None:
    declared = ServiceDiscovery().discover()
    internal = {name for name, service in declared.items() if service.internal}
    assert {"postgres", "minio", "rustfs", "seaweedfs", "clickhouse", "nessie", "trino"} <= internal
    assert not internal & {"dagster", "phlo-api", "observatory"}


def test_compose_generator_development_profile_keeps_core_host_ports(tmp_path) -> None:
    service = ServiceDefinition(
        name="postgres",
        description="postgres",
        category="core",
        default=True,
        compose={"ports": ["10000:5432"]},
    )

    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))
    data = yaml.safe_load(generator.generate_compose([service], output_dir=tmp_path))

    assert data["services"]["postgres"]["ports"] == ["127.0.0.1:10000:5432"]


def test_compose_published_ports_default_to_loopback_with_explicit_opt_in(tmp_path) -> None:
    discovery = ServiceDiscovery()
    services = [discovery.get_service(name) for name in ("postgres", "phlo-api", "observatory")]
    assert all(services)
    generator = ComposeGenerator(discovery)

    local = yaml.safe_load(generator.generate_compose(services, output_dir=tmp_path))["services"]
    public = yaml.safe_load(
        generator.generate_compose(services, output_dir=tmp_path, publish_all_interfaces=True)
    )["services"]
    protected = yaml.safe_load(
        generator.generate_compose(services, output_dir=tmp_path, deployment_profile="production")
    )["services"]

    assert local["postgres"]["ports"] == ["127.0.0.1:${POSTGRES_PORT:-10000}:5432"]
    assert local["phlo-api"]["ports"] == ["127.0.0.1:${PHLO_API_PORT:-4000}:4000"]
    assert local["observatory"]["ports"] == ["127.0.0.1:${OBSERVATORY_PORT:-3001}:3000"]
    assert public["postgres"]["ports"] == ["${POSTGRES_PORT:-10000}:5432"]
    assert public["phlo-api"]["ports"] == ["${PHLO_API_PORT:-4000}:4000"]
    assert public["observatory"]["ports"] == ["${OBSERVATORY_PORT:-3001}:3000"]
    assert local["phlo-api"]["environment"]["HOST"] == "0.0.0.0"
    for name in ("phlo-api", "observatory"):
        assert "ports" not in protected[name]
        # Sign-in is the project's choice: without it the ingress route is open.
        assert f"traefik.http.routers.{name}.middlewares" not in protected[name]["labels"]

    with_sign_in = [
        *services,
        discovery.get_service("oauth2-proxy"),
        discovery.get_service("traefik"),
    ]
    assert all(with_sign_in)
    signed_in = yaml.safe_load(
        generator.generate_compose(
            with_sign_in, output_dir=tmp_path, deployment_profile="production"
        )
    )["services"]
    for name in ("phlo-api", "observatory"):
        assert signed_in[name]["labels"][f"traefik.http.routers.{name}.middlewares"] == (
            "phlo-api-login@docker,phlo-api-auth@docker"
        )
    assert "oauth2-proxy" in signed_in["traefik"]["depends_on"]


def test_compose_does_not_rewrite_explicit_host_binding(tmp_path) -> None:
    service = ServiceDefinition(
        name="custom",
        description="custom",
        category="core",
        default=True,
        compose={
            "ports": ["192.0.2.10:9000:9000", "127.0.0.1:9001:9001", "9002", "${HTTP_PORT:-9003}"]
        },
    )
    rendered = yaml.safe_load(
        ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery())).generate_compose(
            [service], output_dir=tmp_path
        )
    )
    assert rendered["services"]["custom"]["ports"] == [
        "192.0.2.10:9000:9000",
        "127.0.0.1:9001:9001",
        "127.0.0.1::9002",
        "127.0.0.1::${HTTP_PORT:-9003}",
    ]


def test_development_profile_keeps_bundled_backends_open(tmp_path) -> None:
    """The regulated production boundary must not change development access."""
    discovery = ServiceDiscovery()
    data = yaml.safe_load(
        ComposeGenerator(discovery).generate_compose(
            discovery.get_default_services(), output_dir=tmp_path
        )
    )

    for name in ("postgres", "minio", "nessie", "trino"):
        assert data["services"][name]["ports"]

    for name in ("minio", "nessie", "trino"):
        labels = data["services"][name]["labels"]
        assert labels["traefik.enable"] == "true"
    assert "traefik.enable" not in data["services"]["postgres"].get("labels", {})


@pytest.mark.parametrize(
    ("dev_mode", "service_dev_mode"),
    [(True, False), (False, True), (True, True)],
)
def test_compose_generator_rejects_dev_options_for_production_profile(
    tmp_path,
    dev_mode: bool,
    service_dev_mode: bool,
) -> None:
    service = ServiceDefinition(
        name="dagster",
        description="dagster",
        category="orchestration",
        default=True,
        phlo_dev=True,
        compose=dict(_PHLO_DEV_COMPOSE),
        secret_env=_PHLO_DEV_SECRET_ENV,
    )
    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))

    with pytest.raises(ValueError, match="production.*dev_mode.*service_dev_mode"):
        generator.generate_compose(
            [service],
            output_dir=tmp_path,
            dev_mode=dev_mode,
            service_dev_mode=service_dev_mode,
            phlo_src_path="../phlo/src/phlo",
            deployment_profile="production",
        )


def test_production_profile_neutralizes_protected_service_environment_overrides(
    tmp_path,
) -> None:
    service = ServiceDefinition(
        name="postgres",
        description="postgres",
        category="core",
        default=True,
        compose={"environment": {}},
    )
    overrides = {
        "postgres": {
            "environment": {
                "POSTGRES_USER": "phlo",
                "POSTGRES_PASSWORD": "literal-password",
                "MINIO_ROOT_USER": "${MINIO_ROOT_USER:-minio}",
                "MINIO_ROOT_PASSWORD": "${MINIO_ROOT_PASSWORD:-override-password}",
                "UNRELATED": "preserved",
            }
        }
    }

    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))
    data = yaml.safe_load(
        generator.generate_compose(
            [service],
            output_dir=tmp_path,
            user_overrides=overrides,
            deployment_profile="production",
        )
    )
    environment = data["services"]["postgres"]["environment"]

    assert environment == {
        "POSTGRES_USER": "${POSTGRES_USER:?phlo production requires POSTGRES_USER}",
        "POSTGRES_PASSWORD": "${POSTGRES_PASSWORD:?phlo production requires POSTGRES_PASSWORD}",
        "MINIO_ROOT_USER": "${MINIO_ROOT_USER:?phlo production requires MINIO_ROOT_USER}",
        "MINIO_ROOT_PASSWORD": (
            "${MINIO_ROOT_PASSWORD:?phlo production requires MINIO_ROOT_PASSWORD}"
        ),
        "UNRELATED": "preserved",
    }


def test_production_profile_normalizes_list_form_protected_environment_assignments(
    tmp_path,
) -> None:
    service = ServiceDefinition(
        name="postgres",
        description="postgres",
        category="core",
        default=True,
        compose={
            "environment": [
                "POSTGRES_USER=literal-user",
                "POSTGRES_PASSWORD=phlo",
                "MINIO_ROOT_USER=${MINIO_ROOT_USER:-override-user}",
                "MINIO_ROOT_PASSWORD=${MINIO_ROOT_PASSWORD:-minio123}",
                "UNRELATED=preserved",
            ]
        },
    )
    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))

    data = yaml.safe_load(
        generator.generate_compose([service], output_dir=tmp_path, deployment_profile="production")
    )

    assert data["services"]["postgres"]["environment"] == [
        "POSTGRES_USER=${POSTGRES_USER:?phlo production requires POSTGRES_USER}",
        "POSTGRES_PASSWORD=${POSTGRES_PASSWORD:?phlo production requires POSTGRES_PASSWORD}",
        "MINIO_ROOT_USER=${MINIO_ROOT_USER:?phlo production requires MINIO_ROOT_USER}",
        "MINIO_ROOT_PASSWORD=${MINIO_ROOT_PASSWORD:?phlo production requires MINIO_ROOT_PASSWORD}",
        "UNRELATED=preserved",
    ]


def test_production_profile_removes_internal_traefik_labels_but_preserves_other_labels(
    tmp_path,
) -> None:
    service = ServiceDefinition(
        name="trino",
        description="trino",
        category="core",
        default=True,
        compose={
            "labels": {
                "traefik.enable": "true",
                "traefik.http.routers.trino.rule": "Host(`trino.phlo.localhost`)",
                "phlo.metrics.enabled": "false",
            }
        },
        internal=True,
    )
    generator = ComposeGenerator(cast(ServiceDiscovery, FakeDiscovery()))

    production = yaml.safe_load(
        generator.generate_compose([service], output_dir=tmp_path, deployment_profile="production")
    )
    development = yaml.safe_load(generator.generate_compose([service], output_dir=tmp_path))

    assert production["services"]["trino"]["labels"] == {
        "phlo.metrics.enabled": "false",
        "phlo.internal": "true",
    }
    assert development["services"]["trino"]["labels"] == {
        **service.compose["labels"],
        "phlo.internal": "true",
    }


def test_production_profile_renders_bundled_core_without_public_ports_or_credential_defaults(
    tmp_path,
) -> None:
    discovery = ServiceDiscovery()
    generator = ComposeGenerator(discovery)
    compose = generator.generate_compose(
        discovery.get_default_services(),
        output_dir=tmp_path,
        deployment_profile="production",
    )
    data = yaml.safe_load(compose)

    for name in ("postgres", "minio", "nessie", "trino"):
        assert "ports" not in data["services"][name]
        labels = data["services"][name].get("labels", {})
        assert not any(str(label).startswith("traefik.") for label in labels)
    assert data["services"]["dagster"]["ports"] == ["127.0.0.1:${DAGSTER_PORT:-10006}:3000"]
    assert data["services"]["dagster"]["labels"]["traefik.enable"] == "true"
    assert "${POSTGRES_PASSWORD:-phlo}" not in compose
    assert "${MINIO_ROOT_PASSWORD:-minio123}" not in compose


def test_compose_generator_declares_named_volumes(tmp_path) -> None:
    class MinimalFakeDiscovery(FakeDiscovery):
        def resolve_dependencies(
            self, services: list[ServiceDefinition]
        ) -> list[ServiceDefinition]:
            return services

    service = ServiceDefinition(
        name="postgres",
        description="postgres",
        category="core",
        default=True,
        compose={"volumes": ["postgres-data:/var/lib/postgresql/data", "./logs:/logs"]},
    )

    generator = ComposeGenerator(cast(ServiceDiscovery, MinimalFakeDiscovery()))
    compose_yaml = generator.generate_compose(
        services=[service],
        output_dir=tmp_path,
    )

    data = yaml.safe_load(compose_yaml)
    assert data["volumes"] == {"postgres-data": {}}


def test_generate_env_pins_package_versions_for_service_builds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keeps repeated service builds on the installed phlo version, not Docker's stale latest."""
    versions = {"phlo": "9.8.7", "phlo-api": "3.2.1"}
    monkeypatch.setattr("phlo.plugins.compose.env.version", versions.__getitem__)
    service = ServiceDefinition(
        name="phlo-api",
        description="api",
        category="api",
        default=True,
        env_vars={
            "PHLO_VERSION": {
                "default": "",
                "package": "phlo",
                "description": "phlo version to install",
            },
            "PHLO_API_VERSION": {
                "default": "",
                "package": "phlo-api",
                "description": "phlo-api version to install",
            },
        },
    )

    env = generate_env([service])

    assert "PHLO_VERSION=9.8.7" in env
    assert "PHLO_API_VERSION=3.2.1" in env


def test_generate_env_renders_unrecognized_project_overrides(tmp_path) -> None:
    env = generate_env([], env_overrides={"CUSTOM_SETTING": "kept"})
    env_path = tmp_path / ".env"
    env_path.write_text(env)

    assert parse_project_env_file(env_path)["CUSTOM_SETTING"] == "kept"


def test_generate_env_local_keeps_known_non_secret_values_out_of_local_overrides() -> None:
    service = ServiceDefinition(
        name="postgres",
        description="postgres",
        category="core",
        default=True,
        env_vars={
            "POSTGRES_PORT": {
                "default": "5432",
                "description": "Postgres port",
            },
            "POSTGRES_PASSWORD": {
                "default": "postgres",
                "description": "Postgres password",
                "secret": True,
            },
        },
    )

    env_local = generate_env_local(
        [service],
        existing_values={
            "POSTGRES_PORT": "15432",
            "POSTGRES_PASSWORD": "secret",
            "CUSTOM_LOCAL": "kept",
        },
    )

    assert "POSTGRES_PASSWORD=secret" in env_local
    assert "CUSTOM_LOCAL=kept" in env_local
    assert "POSTGRES_PORT=15432" not in env_local


def test_generate_env_local_generates_new_secret_values() -> None:
    service = ServiceDefinition(
        name="postgres",
        description="postgres",
        category="core",
        default=True,
        env_vars={
            "POSTGRES_PASSWORD": {
                "default": "postgres",
                "description": "Postgres password",
                "secret": True,
            },
        },
    )

    env_local = generate_env_local([service])

    assert "POSTGRES_PASSWORD=postgres" not in env_local
    assert re.search(r"POSTGRES_PASSWORD=phlo_[A-Za-z0-9_-]{32,}", env_local)


def test_generate_env_local_uses_s3_safe_minio_root_password() -> None:
    service = ServiceDefinition(
        name="minio",
        description="minio",
        category="core",
        default=True,
        env_vars={
            "MINIO_ROOT_PASSWORD": {
                "default": "minio123",
                "description": "MinIO root password",
                "secret": True,
            },
        },
    )

    env_local = generate_env_local([service])

    assert "MINIO_ROOT_PASSWORD=minio123" not in env_local
    assert re.search(r"MINIO_ROOT_PASSWORD=[a-f0-9]{40}\n", env_local)


def test_generate_env_local_preserves_existing_secret_values() -> None:
    service = ServiceDefinition(
        name="postgres",
        description="postgres",
        category="core",
        default=True,
        env_vars={
            "POSTGRES_PASSWORD": {
                "default": "postgres",
                "description": "Postgres password",
                "secret": True,
            },
        },
    )

    env_local = generate_env_local(
        [service],
        existing_values={"POSTGRES_PASSWORD": "existing-secret"},
    )

    assert "POSTGRES_PASSWORD=existing-secret" in env_local


@pytest.mark.parametrize(
    ("service_name", "required_secrets"),
    (
        ("superset", {"SUPERSET_SECRET_KEY", "SUPERSET_ADMIN_PASSWORD", "POSTGRES_PASSWORD"}),
        ("hasura", {"HASURA_ADMIN_SECRET", "POSTGRES_PASSWORD"}),
        ("polaris", {"POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD"}),
    ),
)
def test_service_credentials_have_no_manifest_defaults_and_survive_regeneration(
    tmp_path, service_name, required_secrets
) -> None:
    discovery = ServiceDiscovery()
    service = discovery.get_service(service_name)
    assert service is not None
    services = [service, discovery.get_service("postgres"), discovery.get_service("minio")]
    assert all(item is not None for item in services)
    secret_names = {name for name, config in service.env_vars.items() if config.get("secret")}
    for name in secret_names:
        assert "default" not in service.env_vars[name]

    compose = ComposeGenerator(discovery).generate_compose([service], output_dir=tmp_path)
    rendered = yaml.safe_load(compose)
    environment = rendered["services"][service_name]["environment"]
    # Credentials travel in the service's secret_env file, never its environment.
    secret_file = rendered["configs"][f"{service_name}-secret-env"]["content"]
    for name in required_secrets:
        assert f"${{{name}:?" in secret_file
        assert f"${{{name}:-" not in secret_file
        assert not any(name in str(value) for value in environment.values())

    secrets_path = tmp_path / ".env.local"
    secrets_path.write_text(generate_env_local(services))
    generated = parse_project_env_file(secrets_path)
    for name in secret_names | required_secrets:
        assert generated[name]
        assert name not in generate_env(services)
    if service_name == "polaris":
        assert re.fullmatch(r"root:[A-Za-z0-9_-]{32,}", generated["POLARIS_ROOT_CREDENTIALS"])

    # Explicit project overrides must not replace credentials already saved locally.
    secrets_path.write_text(
        generate_env_local(
            services,
            env_overrides=dict.fromkeys(secret_names, "replacement"),
            existing_values=generated,
        )
    )
    assert parse_project_env_file(secrets_path) == generated


def test_compose_generator_resolves_source_path_dev_volumes(tmp_path) -> None:
    class MinimalFakeDiscovery(FakeDiscovery):
        def resolve_dependencies(
            self, services: list[ServiceDefinition]
        ) -> list[ServiceDefinition]:
            return services

    service_source = tmp_path / "packages" / "phlo-observatory"
    service_source.mkdir(parents=True)
    service = ServiceDefinition(
        name="observatory",
        description="observatory",
        category="orchestration",
        default=True,
        source_path=service_source,
        dev={"volumes": ["{source_path}:/app", "/app/node_modules"]},
    )

    generator = ComposeGenerator(cast(ServiceDiscovery, MinimalFakeDiscovery()))
    compose_yaml = generator.generate_compose(
        services=[service],
        output_dir=tmp_path / ".phlo",
        dev_mode=True,
        service_dev_mode=True,
    )

    data = yaml.safe_load(compose_yaml)
    observatory = data["services"]["observatory"]
    expected_source = os.path.relpath(service_source, tmp_path / ".phlo")
    assert observatory["volumes"] == [f"{expected_source}:/app", "/app/node_modules"]


def test_services_init_excludes_profile_services_by_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    postgres = _service("postgres", default=True)
    prometheus = _service("prometheus", profile="observability")
    fake_discovery = FakeDiscovery(
        {postgres.name: postgres, prometheus.name: prometheus},
        default_names=(postgres.name,),
    )

    class FakeComposer:
        def __init__(self, _discovery, host_identity=None):
            pass

        def generate_compose(self, services, output_dir, **_kwargs):
            return yaml.safe_dump({"services": {s.name: {} for s in services}})

        def generate_env(self, _services, env_overrides=None):
            return ""

        def generate_env_local(self, _services, env_overrides=None, existing_values=None):
            return ""

        def generate_gitignore(self, _services):
            return ""

        def copy_service_files(self, _services, _output_dir):
            return []

    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: fake_discovery)
    monkeypatch.setattr(init_module, "ComposeGenerator", FakeComposer)

    result = CliRunner().invoke(init_module.init_cmd, [])
    assert result.exit_code == 0
    compose = (tmp_path / ".phlo" / "docker-compose.yml").read_text()
    assert "postgres" in compose
    assert "prometheus" not in compose


def test_services_init_reports_malformed_phlo_yaml_without_traceback(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    (tmp_path / "phlo.yaml").write_text("name: [unterminated\n")
    monkeypatch.chdir(tmp_path)

    from phlo.cli.commands.services import init as init_module

    result = CliRunner().invoke(init_module.init_cmd, ["--force", "--no-dev"])

    assert result.exit_code == 1
    assert "invalid phlo.yaml" in result.output
    assert "Traceback" not in result.output
    assert not isinstance(result.exception, yaml.YAMLError)


def test_services_init_allows_logs_only_phlo_dir(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """A fresh `phlo init` can create .phlo/logs before infrastructure is rendered."""
    postgres = _service("postgres", default=True)
    fake_discovery = FakeDiscovery({postgres.name: postgres}, default_names=(postgres.name,))

    class FakeComposer:
        def __init__(self, _discovery, host_identity=None):
            pass

        def generate_compose(self, services, output_dir, **_kwargs):
            return "services: {}\n"

        def generate_env(self, _services, env_overrides=None):
            return ""

        def generate_env_local(self, _services, env_overrides=None, existing_values=None):
            return ""

        def generate_gitignore(self, _services):
            return ""

        def copy_service_files(self, _services, _output_dir):
            return []

    (tmp_path / ".phlo" / "logs").mkdir(parents=True)
    (tmp_path / ".phlo" / "logs" / "20260503.log").write_text("{}\n")
    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: fake_discovery)
    monkeypatch.setattr(init_module, "ComposeGenerator", FakeComposer)

    result = CliRunner().invoke(init_module.init_cmd, [])

    assert result.exit_code == 0
    assert (tmp_path / ".phlo" / "docker-compose.yml").exists()


def test_services_init_includes_requested_profile_services(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    postgres = _service("postgres", default=True)
    prometheus = _service("prometheus", profile="observability")
    fake_discovery = FakeDiscovery(
        {postgres.name: postgres, prometheus.name: prometheus},
        default_names=(postgres.name,),
    )
    generated_env: dict[str, object] = {}

    class FakeComposer:
        def __init__(self, _discovery, host_identity=None):
            pass

        def generate_compose(self, services, output_dir, **kwargs):
            generated_env.update(kwargs["env_values"])
            return yaml.safe_dump({"services": {s.name: {} for s in services}})

        def generate_env(self, _services, env_overrides=None):
            return ""

        def generate_env_local(self, _services, env_overrides=None, existing_values=None):
            return ""

        def generate_gitignore(self, _services):
            return ""

        def copy_service_files(self, _services, _output_dir):
            return []

    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: fake_discovery)
    monkeypatch.setattr(init_module, "ComposeGenerator", FakeComposer)

    result = CliRunner().invoke(init_module.init_cmd, ["--profile", "observability"])
    assert result.exit_code == 0
    compose = (tmp_path / ".phlo" / "docker-compose.yml").read_text()
    assert "postgres" in compose
    assert "prometheus" in compose
    assert generated_env["OBSERVE_HTTP_ENDPOINT"] == "http://localhost:10010/v1/events"


def test_services_init_uses_lifecycle_planner_for_profiles(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    postgres = _service("postgres", default=True)
    grafana = _service("grafana", profile="observability")
    fake_discovery = FakeDiscovery(
        {postgres.name: postgres, grafana.name: grafana},
        default_names=(postgres.name,),
    )
    copied: list[str] = []

    class FakeComposer:
        def __init__(self, _discovery, host_identity=None):
            pass

        def generate_compose(self, selected, *_args, **_kwargs):
            copied.extend(service.name for service in selected)
            return "services: {}\n"

        def generate_env(self, _services, env_overrides=None):
            return ""

        def generate_env_local(self, _services, env_overrides=None, existing_values=None):
            return ""

        def generate_gitignore(self, _services):
            return ""

        def copy_service_files(self, *_args, **_kwargs):
            return []

    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: fake_discovery)
    monkeypatch.setattr(init_module, "ComposeGenerator", FakeComposer)

    result = CliRunner().invoke(init_module.init_cmd, ["--profile", "observability"])

    assert result.exit_code == 0
    assert copied == ["postgres", "grafana"]


def test_services_init_production_writes_env_local_at_0600(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    postgres = _service("postgres", default=True)
    discovery = FakeDiscovery({postgres.name: postgres}, default_names=(postgres.name,))

    class _FakeComposer:
        def __init__(self, _discovery, host_identity=None) -> None:
            pass

        def generate_compose(self, _services, _output_dir, **_kwargs) -> str:
            return "# Dev mode: false\nservices: {}\n"

        def generate_env(self, _services, **kwargs) -> str:
            return ""

        def generate_env_local(self, _services, **kwargs) -> str:
            return "POSTGRES_PASSWORD=independent-secret\n"

        def generate_gitignore(self, _services) -> str:
            return ""

        def copy_service_files(self, _services, _output_dir) -> list[str]:
            return []

    (tmp_path / "phlo.yaml").write_text(
        "env:\n  POSTGRES_USER: lakehouse\n  MINIO_ROOT_USER: object-admin\n"
    )
    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: discovery)
    monkeypatch.setattr(init_module, "ComposeGenerator", _FakeComposer)

    result = CliRunner().invoke(init_module.init_cmd, ["--production"])
    assert result.exit_code == 0, result.output

    env_local = tmp_path / ".phlo" / "secrets" / ".env"
    assert env_local.exists()
    assert env_local.stat().st_mode & 0o7777 == 0o600
    assert "independent-secret" in env_local.read_text()
    assert not (tmp_path / ".phlo" / "secrets.sops.env").exists()

    # Encryption is opt-in: --encrypt-secrets on a new project writes only the
    # encrypted file, mode 0600, with the same generated values.
    from phlo.config.project_secrets import read_project_secrets

    env_local.unlink()
    result = CliRunner().invoke(init_module.init_cmd, ["--production", "--encrypt-secrets"])
    assert result.exit_code == 0, result.output
    phlo_dir = tmp_path / ".phlo"
    encrypted = phlo_dir / "secrets.sops.env"
    assert not env_local.exists()
    assert encrypted.stat().st_mode & 0o7777 == 0o600
    assert "independent-secret" not in encrypted.read_text()
    assert read_project_secrets(phlo_dir)["POSTGRES_PASSWORD"] == "independent-secret"


def test_services_init_replaces_permissive_env_local_at_0600(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    postgres = _service("postgres", default=True)
    discovery = FakeDiscovery({postgres.name: postgres}, default_names=(postgres.name,))

    class _FakeComposer:
        def __init__(self, _discovery, host_identity=None) -> None:
            pass

        def generate_compose(self, _services, _output_dir, **_kwargs) -> str:
            return "# Dev mode: false\nservices: {}\n"

        def generate_env(self, _services, **kwargs) -> str:
            return ""

        def generate_env_local(self, _services, **kwargs) -> str:
            return "POSTGRES_PASSWORD=independent-secret\n"

        def generate_gitignore(self, _services) -> str:
            return ""

        def copy_service_files(self, _services, _output_dir) -> list[str]:
            return []

    (tmp_path / "phlo.yaml").write_text(
        "env:\n  POSTGRES_USER: lakehouse\n  MINIO_ROOT_USER: object-admin\n"
    )
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    env_local = phlo_dir / ".env.local"
    env_local.write_text("POSTGRES_PASSWORD=independent-secret\n")
    env_local.chmod(0o644)

    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: discovery)
    monkeypatch.setattr(init_module, "ComposeGenerator", _FakeComposer)

    result = CliRunner().invoke(init_module.init_cmd, ["--force", "--production"])
    assert result.exit_code == 0, result.output
    assert env_local.exists()
    assert env_local.stat().st_mode & 0o7777 == 0o600


def test_production_compose_rejects_shared_or_default_workload_identity_references(
    tmp_path,
) -> None:
    postgres = _service("postgres", default=True)
    discovery = FakeDiscovery({postgres.name: postgres}, default_names=(postgres.name,))
    generator = ComposeGenerator(cast(ServiceDiscovery, discovery))

    with pytest.raises(ValueError, match="production workload identities"):
        generator.generate_compose(
            services=[postgres],
            output_dir=tmp_path,
            deployment_profile="production",
            env_values={
                "TRINO_QUERY_ACCESS_KEY": "root",
            },
        )

    # Distinct non-default references render fine.
    compose = generator.generate_compose(
        services=[postgres],
        output_dir=tmp_path,
        deployment_profile="production",
        env_values={
            "PHLO_SERVICE_CREDENTIALS_FILE": "/run/secrets/workload.json",
            "DAGSTER_MINIO_ACCESS_KEY": "d-access",
            "DAGSTER_MINIO_SECRET_KEY": "d-secret",
            "DAGSTER_TRINO_USER": "d-trino",
            "DAGSTER_POSTGRES_USER": "d-pg",
            "DAGSTER_POSTGRES_PASSWORD": "d-pg-pass",
            "TRINO_QUERY_ACCESS_KEY": "q-access",
            "TRINO_QUERY_SECRET_KEY": "q-secret",
            "TRINO_USER": "q-user",
            "TRINO_ROLE": "q_role",
            "NESSIE_CATALOG_ACCESS_KEY": "c-access",
            "NESSIE_CATALOG_SECRET_KEY": "c-secret",
            "QUARKUS_DATASOURCE_USERNAME": "c-pg",
            "QUARKUS_DATASOURCE_PASSWORD": "c-pg-pass",
            "MAINTENANCE_TRINO_USER": "m-user",
            "MAINTENANCE_TRINO_ROLE": "m_role",
            "MAINTENANCE_ACCESS_KEY": "m-access",
            "MAINTENANCE_SECRET_KEY": "m-secret",
        },
    )
    assert "services:" in compose


class _RecordingComposer:
    """Fake composer that records generated files and env overrides."""

    def __init__(self, _discovery):
        self.env_overrides: dict | None = None

    def generate_compose(self, services, output_dir, **_kwargs):
        return "services: {}\n"

    def generate_env(self, _services, env_overrides=None):
        self.env_overrides = env_overrides
        return ""

    def generate_env_local(self, _services, env_overrides=None, existing_values=None):
        return ""

    def generate_gitignore(self, _services):
        return ""

    def copy_service_files(self, _services, _output_dir):
        return []


def _run_services_init_with_composer(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    composer_cls: type,
) -> None:
    postgres = _service("postgres", default=True)
    fake_discovery = FakeDiscovery({postgres.name: postgres}, default_names=(postgres.name,))
    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: fake_discovery)
    monkeypatch.setattr(init_module, "ComposeGenerator", composer_cls)
    result = CliRunner().invoke(init_module.init_cmd, [])
    assert result.exit_code == 0, result.output


def test_services_init_stages_uv_lock_metadata_for_lock_aware_builds(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """uv-managed projects get staged lock metadata and a lock-aware build flag."""
    (tmp_path / "phlo.yaml").write_text("name: lake\n")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "lake"\nversion = "0.1.0"\n')
    (tmp_path / "uv.lock").write_text("version = 1\n")
    composer = _RecordingComposer.__new__(_RecordingComposer)

    _run_services_init_with_composer(monkeypatch, tmp_path, lambda discovery, **_: composer)

    phlo_dir = tmp_path / ".phlo"
    assert (phlo_dir / "pyproject.toml").read_text().startswith("[project]")
    assert (phlo_dir / "uv.lock").read_text().startswith("version = 1")
    assert composer.env_overrides is not None
    assert composer.env_overrides.get("PHLO_UV_LOCKED") == "true"


def test_services_init_without_uv_metadata_keeps_default_build_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Projects without uv metadata are not flagged lock-aware and stage nothing."""
    composer = _RecordingComposer.__new__(_RecordingComposer)

    _run_services_init_with_composer(monkeypatch, tmp_path, lambda discovery, **_: composer)

    phlo_dir = tmp_path / ".phlo"
    assert not (phlo_dir / "pyproject.toml").exists()
    assert not (phlo_dir / "uv.lock").exists()
    assert composer.env_overrides is not None
    assert "PHLO_UV_LOCKED" not in composer.env_overrides


def test_services_init_respects_explicit_uv_lock_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """An explicit phlo.yaml env override wins over the staged-lock default."""
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "lake"\nversion = "0.1.0"\n')
    (tmp_path / "uv.lock").write_text("version = 1\n")
    (tmp_path / "phlo.yaml").write_text(
        'name: lake\ndescription: lake\nenv:\n  PHLO_UV_LOCKED: "false"\n'
    )
    composer = _RecordingComposer.__new__(_RecordingComposer)

    _run_services_init_with_composer(monkeypatch, tmp_path, lambda discovery, **_: composer)

    assert composer.env_overrides is not None
    assert composer.env_overrides.get("PHLO_UV_LOCKED") == "false"


def test_generate_gitignore_ignores_staged_uv_lock_metadata(tmp_path) -> None:
    """Staged lock copies are regenerable artifacts and stay out of version control."""
    discovery = ServiceDiscovery()
    dagster = discovery.get_service("dagster")
    assert dagster is not None

    content = ComposeGenerator(discovery).generate_gitignore([dagster])

    assert "/pyproject.toml" in content
    assert "/uv.lock" in content


def _install_windows_default_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``open()``'s platform default behave like Windows cp1252.

    ``Path.write_text()`` without an explicit encoding resolves to the
    pseudo-encoding ``"locale"``, which means UTF-8 on POSIX runners but
    cp1252 on Windows. Translating that sentinel here reproduces the exact
    Windows behaviour — a dropped ``encoding=`` anywhere in the generation
    path writes cp1252 bytes (em-dash → 0x97) instead of silently passing.
    """
    from pathlib import Path

    real_open = Path.open

    def windows_open(self, mode="r", buffering=-1, encoding=None, *args, **kwargs):
        if encoding == "locale" and "b" not in mode:
            encoding = "cp1252"
        return real_open(self, mode, buffering, encoding, *args, **kwargs)

    monkeypatch.setattr(Path, "open", windows_open)


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ([], "127.0.0.1:${POSTGRES_PORT:-10000}:5432"),
        (["--publish-all-interfaces"], "${POSTGRES_PORT:-10000}:5432"),
    ],
)
def test_services_init_controls_host_port_binding(monkeypatch, tmp_path, flags, expected) -> None:
    service = ServiceDefinition(
        name="postgres",
        description="postgres service",
        category="core",
        default=True,
        compose={"ports": ["${POSTGRES_PORT:-10000}:5432"]},
    )
    fake_discovery = FakeDiscovery({service.name: service}, default_names=(service.name,))
    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: fake_discovery)
    result = CliRunner().invoke(init_module.init_cmd, ["--no-dev", *flags])

    assert result.exit_code == 0, result.output
    generated = yaml.safe_load((tmp_path / ".phlo" / "docker-compose.yml").read_text())
    assert generated["services"]["postgres"]["ports"] == [expected]


def test_services_init_writes_env_defaults_as_utf8_with_non_ascii_descriptions(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Generated .env defaults are UTF-8 on every platform.

    ``Path.write_text()`` falls back to the locale encoding — cp1252 on
    Windows — so a non-ASCII env description (the em-dash that shipped in
    PHLO_OBSERVE_SDK's help text) landed as byte 0x97 and python-dotenv
    could not read the file back as UTF-8: the Windows Compose portability
    failure. Generation must pin UTF-8 rather than inherit the platform
    default.
    """
    from phlo.config.layout import env_defaults_path, env_secrets_path

    _install_windows_default_encoding(monkeypatch)
    service = ServiceDefinition(
        name="postgres",
        description="postgres service",
        category="core",
        default=True,
        env_vars={
            "POSTGRES_EXTRA": {
                "default": "",
                "description": "non-ASCII marker — kept portable",
            }
        },
    )
    fake_discovery = FakeDiscovery({service.name: service}, default_names=(service.name,))
    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: fake_discovery)

    result = CliRunner().invoke(init_module.init_cmd, ["--no-dev", "--allow-insecure"])
    assert result.exit_code == 0, result.output

    phlo_dir = tmp_path / ".phlo"
    defaults = env_defaults_path(phlo_dir).read_bytes().decode("utf-8")
    assert "—" in defaults
    env_secrets_path(phlo_dir).read_bytes().decode("utf-8")


def test_observatory_dev_generates_loopback_scoped_read_contract(tmp_path, monkeypatch):
    from phlo.capabilities import Principal, ResourceRef
    from phlo.capabilities.authorization import DefaultAuthorizationPolicyBackend
    from phlo.cli.commands.services.init import init_cmd
    from phlo.cli.commands.services.preflight import preflight_cmd
    from phlo.infrastructure.sign_in import local_subject

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--auth", "--no-dev"])
    assert result.exit_code == 0, result.output
    for name in ("logs", "audit", "state", "observatory"):
        path = tmp_path / ".phlo" / name
        assert path.is_dir()
        if os.name == "posix":
            assert path.stat().st_uid == os.getuid()
            if name != "logs":
                assert path.stat().st_mode & 0o077 == 0
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert list(config["environments"]) == ["sandbox"]
    assert config["default_environment"] == "sandbox"
    assert config["authentication"] == {"provider": "jwt"}
    compose = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())
    for service in ("phlo-api", "observatory"):
        # Only the sign-in gateway publishes the UI and the API.
        assert "ports" not in compose["services"][service]
    assert all(port.startswith("127.0.0.1:") for port in compose["services"]["gateway"]["ports"])
    roles = yaml.safe_load((tmp_path / "access/roles.yaml").read_text())
    assert roles["subjects"]["users"] == {local_subject(): ["admin"]}
    policy = yaml.safe_load((tmp_path / "access/policies.yaml").read_text())
    backend = DefaultAuthorizationPolicyBackend(policies=policy["policies"])
    actor = Principal(subject=local_subject(), principal_type="user", roles=("admin",))
    from phlo.capabilities import DecisionContext

    context = DecisionContext(environment="sandbox")
    for action, resource, allowed in (
        ("service.read", ResourceRef(resource_type="service", resource_id="env=sandbox"), True),
        (
            "platform_metadata.read",
            ResourceRef(resource_type="platform_metadata", resource_id="project"),
            True,
        ),
        ("service.read", ResourceRef(resource_type="service", resource_id="env=other"), False),
        ("service.manage", ResourceRef(resource_type="service", resource_id="env=sandbox"), False),
        (
            "service.manage",
            ResourceRef(resource_type="service", resource_id="env=sandbox|service_id=trino"),
            False,
        ),
        # An incident can tell people, and that is all of the services it may touch.
        (
            "service.manage",
            ResourceRef(resource_type="service", resource_id="env=sandbox|service_id=alerting"),
            True,
        ),
        # The /api/v1 routes that replaced the unversioned families (ADR 0100).
        ("service.read", ResourceRef(resource_type="service", resource_id="project"), True),
        ("service.read", ResourceRef(resource_type="service", resource_id="name=trino"), True),
        ("audit.read", ResourceRef(resource_type="audit", resource_id="run_id=r1"), True),
        ("audit.read", ResourceRef(resource_type="audit", resource_id="env=other"), False),
        ("maintenance.read", ResourceRef(resource_type="maintenance", resource_id="project"), True),
        (
            "run.read",
            ResourceRef(resource_type="run", resource_id="project_id=demo|run_id=r1|attempt=1"),
            True,
        ),
        ("run.read", ResourceRef(resource_type="run", resource_id="env=other"), False),
        ("admin.manage", ResourceRef(resource_type="maintenance", resource_id="project"), False),
    ):
        assert backend.explain_decision(actor, action, resource, context).allowed is allowed
    checked = CliRunner().invoke(preflight_cmd, ["--observatory-dev", "--json"])
    assert checked.exit_code == 0, checked.output


@pytest.mark.parametrize("flags", [[], ["--no-auth"], ["--observatory-dev"]])
def test_the_local_stack_has_no_sign_in_unless_asked(tmp_path, monkeypatch, flags):
    from phlo.capabilities.authentication import StaticAuthenticationProvider
    from phlo.cli.commands.services.init import init_cmd
    from phlo.cli.commands.services.preflight import preflight_cmd
    from phlo.infrastructure.sign_in import LOCAL_SIGN_IN_SERVICES, is_no_auth

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--no-dev", *flags])
    assert result.exit_code == 0, result.output
    assert "without sign-in as dev_user" in result.output
    assert "Use --auth to require sign-in" in result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert is_no_auth(config)
    assert config["authentication"] == {
        "provider": "static",
        "static": {"enabled": True, "dev_mode": True},
    }
    # The choice stands in one place, so that changing it there changes it.
    assert config["services"]["phlo-api"] == {"enabled": True}
    assert "env" not in config
    compose = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())
    for name in LOCAL_SIGN_IN_SERVICES:
        assert name not in config["services"]
        assert name not in compose["services"]
    for service in ("phlo-api", "observatory"):
        ports = compose["services"][service]["ports"]
        assert ports and all(str(port).startswith("127.0.0.1:") for port in ports)
    roles = yaml.safe_load((tmp_path / "access/roles.yaml").read_text())
    assert roles["subjects"]["users"] == {"dev_user": ["admin"]}
    assert StaticAuthenticationProvider  # the API's no-login provider still exists
    checked = CliRunner().invoke(preflight_cmd, ["--observatory-dev", "--json"])
    assert checked.exit_code == 0, checked.output


@pytest.mark.parametrize(
    "flags",
    [
        ["--no-auth", "--no-observatory-dev"],
        ["--auth", "--no-observatory-dev"],
        ["--auth", "--no-auth"],
        ["--auth", "--production"],
        ["--auth", "--publish-all-interfaces"],
    ],
)
def test_auth_flags_refuse_conflicting_options(tmp_path, monkeypatch, flags):
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--no-dev", *flags])
    assert result.exit_code != 0
    assert not (tmp_path / "phlo.yaml").exists()


def test_observatory_dev_with_production_is_still_a_contradiction(tmp_path, monkeypatch):
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--observatory-dev", "--no-dev", "--production"])
    assert result.exit_code != 0
    assert "with --production needs --no-auth" in result.output
    assert not (tmp_path / "phlo.yaml").exists()


def test_observatory_dev_on_all_interfaces_renders_with_a_warning(tmp_path, monkeypatch):
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(
        init_cmd, ["--observatory-dev", "--no-dev", "--publish-all-interfaces"]
    )
    assert result.exit_code == 0, result.output
    assert "anyone who can reach the web UI and API ports acts as dev_user" in result.output
    compose = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())
    for service in ("phlo-api", "observatory"):
        ports = compose["services"][service]["ports"]
        assert ports
        assert not any(port.startswith(("127.0.0.1:", "[::1]:")) for port in ports)


@pytest.mark.parametrize(
    "services",
    [
        {"nessie": {"memory": "2g"}, "dagster": {"environment": {"TZ": "Europe/London"}}},
        {"dagster": {"logging": {"max_size": "50m"}, "ports": ["127.0.0.1:3000:3000"]}},
        {"dagster": {"files": {"dagster/dagster.yaml": {"source": "config/dagster.yaml"}}}},
    ],
)
def test_changing_a_service_before_the_first_init_keeps_observatory(
    tmp_path, monkeypatch, services
):
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config/dagster.yaml").write_text("telemetry:\n  enabled: false\n")
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "lake", "services": services}))
    result = CliRunner().invoke(init_cmd, ["--no-dev"])
    assert result.exit_code == 0, result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    for name, override in services.items():
        assert config["services"][name] == override
    assert config["environments"]["sandbox"]["dagster_location"]
    compose = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())
    assert {"phlo-api", "observatory"} <= set(compose["services"])


@pytest.mark.parametrize(
    ("override", "named"),
    [
        ({"command": ["dagster-webserver", "-m", "ours"]}, "services.dagster.command"),
        (
            {"files": {"dagster/workspace.yaml": {"source": "workspace.yaml", "mode": "replace"}}},
            "services.dagster.files",
        ),
    ],
)
def test_own_code_locations_must_be_named_for_observatory(tmp_path, monkeypatch, override, named):
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    (tmp_path / "workspace.yaml").write_text("load_from: []\n")
    document = {"name": "lake", "services": {"dagster": override}}
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump(document))
    result = CliRunner().invoke(init_cmd, ["--observatory-dev", "--no-dev"])
    assert result.exit_code != 0
    assert named in result.output and "environments:" in result.output


def _staging_project(tmp_path):
    (tmp_path / "phlo.yaml").write_text("name: staging-lake\nenv:\n  PHLO_ENVIRONMENT: staging\n")


def test_plain_init_in_a_non_development_environment_skips_the_dev_sign_in(tmp_path, monkeypatch):
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    _staging_project(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--no-dev"])
    assert result.exit_code == 0, result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert "authentication" not in config
    assert config["env"]["PHLO_ENVIRONMENT"] == "staging"


def test_observatory_dev_in_a_non_development_environment_warns_and_proceeds(tmp_path, monkeypatch):
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    _staging_project(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--observatory-dev", "--no-dev"])
    assert result.exit_code == 0, result.output
    assert "Warning: --observatory-dev in environment 'staging'" in result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert config["authentication"]["static"] == {"enabled": True, "dev_mode": True}
    # The configured environment is never rewritten to development.
    assert config["env"]["PHLO_ENVIRONMENT"] == "staging"
    assert "environment" not in config["services"]["phlo-api"]


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (["--dev", "--no-dev"], "Cannot specify both --dev and --no-dev"),
        (["--service-dev", "--no-dev"], "Cannot specify both --service-dev and --no-dev"),
        (["--production", "--dev"], "Production cannot be combined"),
        (["--dev", "--phlo-source", "missing-source"], "--phlo-source must point"),
    ],
)
def test_services_init_rejects_invalid_dev_modes_without_generating_files(
    monkeypatch, tmp_path, flags, message
) -> None:
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    (tmp_path / "missing-source").mkdir()
    result = CliRunner().invoke(init_cmd, flags)

    assert result.exit_code == 1
    assert message in result.output
    assert not (tmp_path / ".phlo" / "docker-compose.yml").exists()


def test_regenerate_compose_writes_env_defaults_as_utf8_with_non_ascii_descriptions(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The add/remove regeneration path must honour the same UTF-8 contract."""
    from phlo.cli.commands.services.utils import _regenerate_compose
    from phlo.config.layout import env_defaults_path

    _install_windows_default_encoding(monkeypatch)
    service = ServiceDefinition(
        name="postgres",
        description="postgres service",
        category="core",
        default=True,
        env_vars={
            "POSTGRES_EXTRA": {
                "default": "",
                "description": "non-ASCII marker — kept portable",
            }
        },
    )
    fake_discovery = FakeDiscovery({service.name: service}, default_names=(service.name,))
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()

    _regenerate_compose(fake_discovery, {}, phlo_dir)

    defaults = env_defaults_path(phlo_dir).read_bytes().decode("utf-8")
    assert "—" in defaults


def test_regenerate_compose_records_rewritten_files_in_the_upgrade_baseline(
    tmp_path,
) -> None:
    """A stack changed by `services add` must not look hand-edited to `phlo upgrade`."""
    import hashlib
    import json

    from phlo.cli.commands.services.utils import _regenerate_compose

    service = ServiceDefinition(
        name="postgres", description="postgres service", category="core", default=True
    )
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    baseline = phlo_dir / "upgrade-baseline.json"
    baseline.write_text(
        json.dumps(
            {
                "files": {".phlo/docker-compose.yml": "stale", ".phlo/kept.txt": "kept"},
                "distributions": {"phlo": "0.19.0"},
            }
        )
    )

    _regenerate_compose(
        FakeDiscovery({service.name: service}, default_names=(service.name,)), {}, phlo_dir
    )

    recorded = json.loads(baseline.read_text())
    compose = (phlo_dir / "docker-compose.yml").read_bytes()
    assert recorded["files"][".phlo/docker-compose.yml"] == hashlib.sha256(compose).hexdigest()
    assert recorded["files"][".phlo/kept.txt"] == "kept"
    assert recorded["distributions"] == {"phlo": "0.19.0"}


def test_services_init_refuses_a_non_empty_folder_without_a_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Where `phlo init` refused, `phlo services init` must not build a stack either."""
    from phlo.cli.commands.services.init import init_cmd

    (tmp_path / "notes.txt").write_text("not a phlo project\n")
    (tmp_path / ".DS_Store").write_bytes(b"")
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(init_cmd, [])

    assert result.exit_code == 1
    assert "doesn't look like a phlo project" in result.output
    assert "Run: phlo init" in result.output
    assert "Traceback" not in result.output
    assert not (tmp_path / "phlo.yaml").exists()
    assert not (tmp_path / ".phlo").exists()


def test_services_init_records_requested_profile_services_as_enabled(tmp_path, capsys) -> None:
    """Profiles chosen at init stay part of the stack for later starts and regenerations."""
    import yaml

    from phlo.cli.commands.services.init import _record_profile_services
    from phlo.cli.commands.services.planner import ServiceSelectionPlan

    config_file = tmp_path / "phlo.yaml"
    config_file.write_text(
        "name: lake\nservices:\n  observatory:\n    enabled: true\n  grafana:\n    enabled: false\n"
    )
    kernels = ServiceDefinition(name="phlo-notebook-kernels", description="k", profile="notebooks")
    grafana = ServiceDefinition(name="grafana", description="g", profile="notebooks")
    postgres = ServiceDefinition(name="postgres", description="p", default=True)
    plan = ServiceSelectionPlan(
        selected_services=(postgres, kernels, grafana),
        disabled_names=frozenset({"grafana"}),
        requested_names=(),
        profiles=("notebooks",),
    )

    _record_profile_services(config_file, plan, ("notebooks",))

    services = yaml.safe_load(config_file.read_text())["services"]
    assert services["enabled"] == ["phlo-notebook-kernels"]
    assert "grafana" not in capsys.readouterr().out
    assert services["observatory"] == {"enabled": True}
    assert services["grafana"] == {"enabled": False}


def test_services_init_guard_ignores_macos_folder_metadata(tmp_path) -> None:
    from phlo.cli.commands.services.init import _require_project_folder

    (tmp_path / ".DS_Store").write_bytes(b"")
    (tmp_path / ".phlo" / "logs").mkdir(parents=True)

    _require_project_folder(tmp_path / "phlo.yaml")


def test_adding_a_service_keeps_the_local_sign_in(tmp_path, monkeypatch):
    """Verify regenerating the stack keeps services phlo.yaml enables by name."""
    from phlo.cli.commands.services import utils as service_utils
    from phlo.cli.commands.services.init import init_cmd
    from phlo.plugins.discovery.services import ServiceDiscovery

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--auth", "--no-dev"])
    assert result.exit_code == 0, result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    config["services"]["enabled"] = ["pgweb"]
    service_utils._regenerate_compose(ServiceDiscovery(), config, tmp_path / ".phlo")

    services = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())["services"]
    assert {"oauth2-proxy", "dex", "gateway", "pgweb"} <= set(services)
    # pgweb's UI joins the others behind sign-in.
    assert "ports" not in services["pgweb"]
    assert any(":8081" in item for item in services["gateway"]["command"])


@pytest.mark.parametrize("flags", [["--production"], ["--publish-all-interfaces"]])
def test_no_auth_is_the_operators_choice_outside_loopback_development(tmp_path, monkeypatch, flags):
    from phlo.cli.commands.services.init import init_cmd
    from phlo.infrastructure.sign_in import is_no_auth

    (tmp_path / "phlo.yaml").write_text(
        "name: lake\nenv:\n  POSTGRES_USER: lakehouse\n  MINIO_ROOT_USER: object-admin\n"
    )
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--no-auth", "--no-dev", *flags])
    assert result.exit_code == 0, result.output
    assert "anyone who can reach" in result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert is_no_auth(config)
    assert "environment" not in config["services"]["phlo-api"]


def test_adding_sign_in_later_drops_the_no_login_user(tmp_path, monkeypatch):
    from phlo.cli.commands.services.init import init_cmd
    from phlo.infrastructure.sign_in import is_local_sign_in

    monkeypatch.chdir(tmp_path)
    assert CliRunner().invoke(init_cmd, ["--no-auth", "--no-dev"]).exit_code == 0
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    for key in ("authentication", "api"):
        config.pop(key)
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump(config))
    for path in (tmp_path / "access").iterdir():
        path.unlink()

    result = CliRunner().invoke(init_cmd, ["--no-dev", "--force", "--auth"])
    assert result.exit_code == 0, result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert is_local_sign_in(config)
    assert "PHLO_AUTH_DEV_MODE" not in (tmp_path / "phlo.yaml").read_text()


def test_services_init_force_keeps_the_projects_enabled_and_disabled_services(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Regression: re-init dropped `services.enabled/disabled`, so a removed
    default (MinIO swapped for RustFS) came back."""
    minio = _service("minio", default=True)
    rustfs = _service("rustfs")
    fake_discovery = FakeDiscovery(
        {minio.name: minio, rustfs.name: rustfs}, default_names=(minio.name,)
    )

    class FakeComposer:
        def __init__(self, _discovery, host_identity=None):
            pass

        def generate_compose(self, services, output_dir, **_kwargs):
            return yaml.safe_dump({"services": {s.name: {} for s in services}})

        def generate_env(self, _services, env_overrides=None):
            return ""

        def generate_env_local(self, _services, env_overrides=None, existing_values=None):
            return ""

        def generate_gitignore(self, _services):
            return ""

        def copy_service_files(self, _services, _output_dir):
            return []

    (tmp_path / "phlo.yaml").write_text(
        "name: swap\nservices:\n  enabled: [rustfs]\n  disabled: [minio]\n"
    )
    monkeypatch.chdir(tmp_path)
    from phlo.cli.commands.services import init as init_module

    monkeypatch.setattr(init_module, "ServiceDiscovery", lambda: fake_discovery)
    monkeypatch.setattr(init_module, "ComposeGenerator", FakeComposer)

    result = CliRunner().invoke(init_module.init_cmd, ["--force", "--no-dev"])
    assert result.exit_code == 0, result.output
    compose = yaml.safe_load((tmp_path / ".phlo" / "docker-compose.yml").read_text())
    assert set(compose["services"]) == {"rustfs"}


@pytest.mark.parametrize(
    ("setting", "value"),
    (
        ("TRINO_AUTH_TYPE", "PASSWORD"),
        ("TRINO_HTTPS_ENABLED", "true"),
        ("TRINO_ACCESS_CONTROL_TYPE", "file"),
    ),
)
def test_trino_settings_phlo_never_applied_stop_init(tmp_path, monkeypatch, setting, value):
    # They used to be accepted and ignored, so Trino looked secured when it was not.
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "demo", "env": {setting: value}}))
    result = CliRunner().invoke(init_cmd, ["--no-dev"])
    assert result.exit_code != 0
    assert f"{setting} is set but trino does not apply it" in result.output


def test_retired_trino_setting_in_the_shell_stops_init(tmp_path, monkeypatch):
    # `phlo services start` reads the shell too, so init must not let it pass.
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TRINO_AUTH_TYPE", "PASSWORD")
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "demo"}))
    result = CliRunner().invoke(init_cmd, ["--no-dev"])
    assert result.exit_code != 0
    assert "TRINO_AUTH_TYPE is set but trino does not apply it" in result.output


def test_off_values_of_retired_trino_settings_are_allowed(tmp_path, monkeypatch):
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump(
            {"name": "demo", "env": {"TRINO_HTTPS_ENABLED": "false", "TRINO_AUTH_TYPE": ""}}
        )
    )
    result = CliRunner().invoke(init_cmd, ["--no-dev"])
    assert result.exit_code == 0, result.output


def test_a_project_from_an_earlier_release_keeps_starting(tmp_path, monkeypatch):
    # Earlier releases generated TRINO_OAUTH2_CLIENT_SECRET in every project; on
    # its own it never did anything, so an upgraded project must not be refused.
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    secrets = tmp_path / ".phlo" / "secrets"
    secrets.mkdir(parents=True)
    (secrets / ".env").write_text("TRINO_OAUTH2_CLIENT_SECRET=generated-long-ago-0123456789\n")
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "demo"}))
    result = CliRunner().invoke(init_cmd, ["--no-dev", "--force"])
    assert "TRINO_OAUTH2_CLIENT_SECRET" not in result.output
    assert result.exit_code == 0, result.output
