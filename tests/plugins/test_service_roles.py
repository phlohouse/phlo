"""Service roles bind consumers to whichever enabled service provides them."""

from __future__ import annotations

import pytest

from phlo.plugins.discovery._service_definition import ServiceDefinition
from phlo.plugins.discovery.service_manifest import ServiceManifestResolver
from phlo.plugins.discovery.service_roles import ServiceRoleError


def _store(name: str, *, default: bool) -> ServiceDefinition:
    return ServiceDefinition(
        name=name,
        description=name,
        default=default,
        provides={
            "object_store": {
                "endpoint": f"http://{name}:9000",
                "access_key": f"${{{name.upper()}_USER:-{name}}}",
            }
        },
    )


MINIO = _store("minio", default=True)
RUSTFS = _store("rustfs", default=False)
RUSTFS_SETUP = ServiceDefinition(name="rustfs-setup", description="", depends_on=["rustfs"])
ENGINE = ServiceDefinition(
    name="engine",
    description="",
    depends_on=["catalog"],
    requires=["object_store"],
    compose={"environment": {"S3": "{{object_store.endpoint}}", "N": 1}},
    configs={"creds": {"content": "key = {{ object_store.access_key }}\n"}},
    env_vars={"ENGINE_S3": {"default": "{{object_store.endpoint}}/"}},
)
CATALOG = ServiceDefinition(name="catalog", description="")
AVAILABLE = [MINIO, RUSTFS, RUSTFS_SETUP, ENGINE, CATALOG]


def _expand(requested, excluded=()):
    return {
        service.name: service
        for service in ServiceManifestResolver.expand_dependencies(
            requested, available_services=AVAILABLE, excluded=excluded
        )
    }


def test_default_provider_is_bound_when_none_is_enabled() -> None:
    services = _expand([ENGINE])
    engine = services["engine"]
    assert set(services) == {"engine", "catalog", "minio"}
    assert engine.depends_on == ["catalog", "minio"]
    assert engine.compose["environment"] == {"S3": "http://minio:9000", "N": 1}
    assert engine.configs["creds"]["content"] == "key = ${MINIO_USER:-minio}\n"
    assert engine.env_vars["ENGINE_S3"]["default"] == "http://minio:9000/"
    # The shared definition is not mutated.
    assert ENGINE.compose["environment"]["S3"] == "{{object_store.endpoint}}"


def test_enabled_provider_replaces_the_default_without_naming_it() -> None:
    services = _expand([ENGINE, RUSTFS], excluded={"minio"})
    assert "minio" not in services
    assert {"rustfs", "rustfs-setup"} <= set(services)
    assert services["engine"].depends_on == ["catalog", "rustfs"]
    assert services["engine"].compose["environment"]["S3"] == "http://rustfs:9000"


def test_two_enabled_providers_bind_consumers_to_the_default() -> None:
    services = _expand([MINIO, RUSTFS, ENGINE])
    assert {"minio", "rustfs"} <= set(services)
    assert services["engine"].compose["environment"]["S3"] == "http://minio:9000"


def test_two_enabled_providers_without_a_default_are_ambiguous() -> None:
    other = _store("other", default=False)
    with pytest.raises(ServiceRoleError, match="other, rustfs"):
        ServiceManifestResolver.expand_dependencies(
            [other, RUSTFS, ENGINE], available_services=[other, *AVAILABLE], excluded={"minio"}
        )


def test_missing_provider_fails_with_the_installed_options() -> None:
    with pytest.raises(ServiceRoleError, match="installed providers: rustfs"):
        _expand([ENGINE], excluded={"minio"})


def test_placeholder_without_requires_is_rejected() -> None:
    sneaky = ServiceDefinition(
        name="sneaky", description="", compose={"environment": {"S3": "{{object_store.endpoint}}"}}
    )
    with pytest.raises(ServiceRoleError, match="without listing them under requires"):
        ServiceManifestResolver.expand_dependencies([sneaky], available_services=AVAILABLE)


def test_unknown_role_value_names_the_provider() -> None:
    reader = ServiceDefinition(
        name="reader",
        description="",
        requires=["object_store"],
        compose={"environment": {"REGION": "{{object_store.region}}"}},
    )
    with pytest.raises(ServiceRoleError, match="minio does not declare 'region'"):
        ServiceManifestResolver.expand_dependencies([reader], available_services=AVAILABLE)


def test_unknown_role_value_names_a_provider_bound_through_depends_on() -> None:
    from phlo.plugins.discovery.service_roles import RoleBinder

    reader = ServiceDefinition(
        name="reader",
        description="",
        depends_on=["rustfs"],
        requires=["object_store"],
        compose={"environment": {"REGION": "{{object_store.region}}"}},
    )
    with pytest.raises(ServiceRoleError, match="rustfs does not declare 'region'"):
        RoleBinder([MINIO, RUSTFS, reader], AVAILABLE).bind(reader)


def test_rendered_definitions_can_skip_binding() -> None:
    services = ServiceManifestResolver.expand_dependencies(
        [ENGINE], available_services=AVAILABLE, bind_roles=False
    )
    assert [service.name for service in services] == ["catalog", "engine"]


@pytest.mark.parametrize(
    "field,value",
    [("requires", ["Object-Store"]), ("provides", {"object_store": {"endpoint": 9000}})],
)
def test_role_declarations_are_validated(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=field):
        ServiceDefinition(name="bad", description="", **{field: value})


def test_shipped_manifests_bind_object_store_to_minio_by_default() -> None:
    from phlo.plugins.discovery.services import ServiceDiscovery

    discovery = ServiceDiscovery()
    services = discovery.discover()
    providers = sorted(
        name for name, service in services.items() if "object_store" in service.provides
    )
    assert {"minio", "rustfs"} <= set(providers)
    trino = services.get("trino")
    if trino is None:
        pytest.skip("phlo-trino is not installed")  # reason: optional provider package
    bound = {
        service.name: service
        for service in ServiceManifestResolver.expand_dependencies(
            [trino], available_services=list(services.values())
        )
    }
    assert "minio" in bound["trino"].depends_on
    assert bound["trino"].compose["environment"]["S3_ENDPOINT"] == "http://minio:9000"


def test_shipped_object_store_secrets_are_required_expressions() -> None:
    """Role values replace consumer fallbacks, so a provider's secret must fail
    closed rather than carry a default credential."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    for service in ServiceDiscovery().discover().values():
        values = service.provides.get("object_store")
        if values is not None:
            assert values["secret_key"].startswith("${") and ":?" in values["secret_key"]


USER = ServiceDefinition(
    name="orchestrator",
    description="",
    uses=["object_store"],
    compose={
        "environment": {"S3": "{{object_store.endpoint}}", "HOME": "/opt"},
        "command": ["run", "--s3={{object_store.endpoint}}", "--fast"],
    },
    secret_env={"variables": {"KEY": "{{object_store.access_key}}", "TOKEN": "x"}},
    env_vars={"ORCH_S3": {"default": "{{object_store.endpoint}}"}, "ORCH_PORT": {"default": "1"}},
)


def test_used_role_binds_like_a_required_one_when_a_provider_is_installed() -> None:
    services = {
        service.name: service
        for service in ServiceManifestResolver.expand_dependencies(
            [USER], available_services=[MINIO, USER]
        )
    }
    assert services["orchestrator"].depends_on == ["minio"]
    assert services["orchestrator"].compose["environment"]["S3"] == "http://minio:9000"


def test_used_role_without_a_provider_drops_the_settings_that_read_it() -> None:
    services = {
        service.name: service
        for service in ServiceManifestResolver.expand_dependencies(
            [USER], available_services=[RUSTFS, USER]
        )
    }
    user = services["orchestrator"]
    assert set(services) == {"orchestrator"}
    assert user.depends_on == []
    assert user.compose["environment"] == {"HOME": "/opt"}
    assert user.compose["command"] == ["run", "--fast"]
    assert user.secret_env == {"variables": {"TOKEN": "x"}}
    assert user.env_vars == {"ORCH_PORT": {"default": "1"}}


def test_a_role_cannot_be_both_required_and_used() -> None:
    with pytest.raises(ValueError, match="either required or used"):
        ServiceDefinition(
            name="x", description="", requires=["object_store"], uses=["object_store"]
        )
