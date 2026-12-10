"""Service roles bind consumers to whichever enabled service provides them."""

from __future__ import annotations

from dataclasses import replace

import pytest

from phlo.plugins.discovery._service_definition import ServiceDefinition
from phlo.plugins.discovery.service_manifest import ServiceManifestResolver
from phlo.plugins.discovery.service_roles import RoleBinder, ServiceRoleError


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


CLIENT = ServiceDefinition(
    name="api",
    description="",
    client_of=["query_engine"],
    compose={"environment": {"MODE": "x", "SHARED": "mine"}},
    secret_env={"user": "999:999", "variables": {"TOKEN": "t"}},
)


def _engine_service(name: str, **settings: dict[str, str]) -> ServiceDefinition:
    return ServiceDefinition(
        name=name, description=name, client_settings={"query_engine": settings}
    )


def test_every_enabled_engine_hands_its_clients_their_settings() -> None:
    warehouse = _engine_service(
        "warehouse",
        environment={"WAREHOUSE_DB": "default", "SHARED": "theirs"},
        secret_env={"WAREHOUSE_PASSWORD": "${WAREHOUSE_PASSWORD:?generate it}"},
    )
    lake = _engine_service("lake", secret_env={"LAKE_TOKEN": "${LAKE_TOKEN:?}"})
    services = {
        service.name: service
        for service in ServiceManifestResolver.expand_dependencies(
            [CLIENT, warehouse, lake], available_services=[CLIENT, warehouse, lake]
        )
    }
    api = services["api"]
    # The client keeps its own value where both set one.
    assert api.compose["environment"] == {"WAREHOUSE_DB": "default", "SHARED": "mine", "MODE": "x"}
    assert api.secret_env == {
        "user": "999:999",
        "variables": {
            "LAKE_TOKEN": "${LAKE_TOKEN:?}",
            "WAREHOUSE_PASSWORD": "${WAREHOUSE_PASSWORD:?generate it}",
            "TOKEN": "t",
        },
    }
    assert "warehouse" not in api.depends_on  # a client runs without any engine


def test_an_installed_engine_that_is_not_enabled_hands_nothing() -> None:
    warehouse = _engine_service("warehouse", secret_env={"WAREHOUSE_PASSWORD": "${W:?}"})
    services = ServiceManifestResolver.expand_dependencies(
        [CLIENT], available_services=[CLIENT, warehouse]
    )
    assert services[0].secret_env == CLIENT.secret_env
    assert services[0].compose == CLIENT.compose


def test_a_rendered_profile_engine_hands_settings_only_once_the_project_enables_it() -> None:
    """Every installed profile service is rendered; only enabled ones start by default."""
    optional = replace(
        _engine_service("warehouse", secret_env={"WAREHOUSE_PASSWORD": "${W:?}"}),
        profile="analytics",
    )
    always = _engine_service("lake", environment={"LAKE_URL": "http://lake"})

    def api_for(config: dict | None) -> ServiceDefinition:
        services = ServiceManifestResolver.expand_dependencies(
            [CLIENT, optional, always],
            available_services=[CLIENT, optional, always],
            project_config=config,
        )
        return next(service for service in services if service.name == "api")

    idle = api_for({"services": {"enabled": []}})
    assert "WAREHOUSE_PASSWORD" not in idle.secret_env["variables"]
    assert idle.compose["environment"]["LAKE_URL"] == "http://lake"

    for config in (
        {"services": {"enabled": ["warehouse"]}},
        {"services": {"warehouse": {"enabled": True}}},
        None,  # no project to ask: every service given counts as running
    ):
        assert "WAREHOUSE_PASSWORD" in api_for(config).secret_env["variables"]


def test_binding_a_client_again_adds_nothing() -> None:
    """Compose generation binds roles a second time, without the project's selection."""
    optional = replace(
        _engine_service("warehouse", environment={"WAREHOUSE_DB": "default"}), profile="analytics"
    )
    services = [CLIENT, optional]
    (api,) = (
        service
        for service in ServiceManifestResolver.expand_dependencies(
            services, available_services=services, project_config={"services": {}}
        )
        if service.name == "api"
    )

    again = RoleBinder([api, optional], [api, optional]).bind(api)

    assert api.client_of == []
    assert again.compose == api.compose
    assert "WAREHOUSE_DB" not in again.compose["environment"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("client_of", ["Query-Engine"]),
        ("client_settings", {"query_engine": {"volumes": {"a": "b"}}}),
        ("client_settings", {"query_engine": {"environment": {"PORT": 1}}}),
    ],
)
def test_client_declarations_are_validated(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=field):
        ServiceDefinition(name="bad", description="", **{field: value})


def test_shipped_clickhouse_hands_the_api_its_credentials() -> None:
    from phlo.plugins.discovery.services import ServiceDiscovery

    services = ServiceDiscovery().discover()
    api, clickhouse = services.get("phlo-api"), services.get("clickhouse")
    if api is None or clickhouse is None:
        pytest.skip("phlo-api or phlo-clickhouse is not installed")  # reason: optional packages
    bound = {
        service.name: service
        for service in ServiceManifestResolver.expand_dependencies(
            [api, clickhouse], available_services=list(services.values())
        )
    }
    password = bound["phlo-api"].secret_env["variables"]["CLICKHOUSE_PASSWORD"]
    assert password.startswith("${CLICKHOUSE_PASSWORD:?")
    alone = ServiceManifestResolver.expand_dependencies(
        [api], available_services=list(services.values())
    )
    api_alone = next(service for service in alone if service.name == "phlo-api")
    assert "CLICKHOUSE_PASSWORD" not in api_alone.secret_env["variables"]
