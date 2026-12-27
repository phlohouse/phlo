"""Service roles bind consumers to whichever enabled service provides them."""

from __future__ import annotations

from dataclasses import replace

import pytest

from phlo.plugins.discovery._service_definition import ServiceDefinition
from phlo.plugins.discovery.service_manifest import (
    ServiceManifestResolver,
    _apply_configured_roles,
)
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

    secrets = {"secret_key", "gcs_key", "azure_key"}
    for service in ServiceDiscovery().discover().values():
        values = dict(service.provides.get("object_store") or {})
        if service.provides_generator is not None:
            # A provider whose credentials depend on phlo.yaml declares them there.
            protocol = values.get("protocol", "s3")
            location = (
                "abfss://lake@acmedata.dfs.core.windows.net"
                if protocol == "abfss"
                else f"{protocol}://bucket"
            )
            config = {"object_store": {"provider": service.name, "location": location}}
            if values.get("protocol", "s3") == "s3":
                config["object_store"]["region"] = "eu-west-2"
            values.update(service.provides_generator(config).get("object_store", {}))
        if values:
            assert secrets & set(values), service.name
        for key in secrets & set(values):
            assert values[key].startswith("${") and ":?" in values[key], (service.name, key)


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


MINIO_SETUP = ServiceDefinition(name="minio-setup", description="", depends_on=["minio"])
BUCKET = ServiceDefinition(
    name="bucket",
    description="a bucket outside the stack",
    external=True,
    provides={"object_store": {"access_key": "${BUCKET_KEY:?set it}"}},
    provides_generator=lambda config: (
        {"object_store": {"endpoint": config["object_store"]["endpoint"]}}
        if (config.get("object_store") or {}).get("provider") == "bucket"
        else {}
    ),
)
OUTSIDE = {"object_store": {"provider": "bucket", "endpoint": "https://s3.example"}}


def _expand_with_config(requested, config, available=(MINIO, MINIO_SETUP, BUCKET, ENGINE, CATALOG)):
    return {
        service.name: service
        for service in ServiceManifestResolver.expand_dependencies(
            requested, available_services=list(available), project_config=config
        )
    }


def test_phlo_yaml_object_store_replaces_the_bundled_provider_and_its_companions() -> None:
    services = _expand_with_config([MINIO, MINIO_SETUP, ENGINE], OUTSIDE)
    assert "minio" not in services and "minio-setup" not in services
    assert services["bucket"].external
    engine = services["engine"]
    # Values computed from phlo.yaml and the manifest's own both reach consumers.
    assert engine.compose["environment"]["S3"] == "https://s3.example"
    assert engine.configs["creds"]["content"] == "key = ${BUCKET_KEY:?set it}\n"
    # Nothing in Compose can wait for a bucket outside the stack.
    assert engine.depends_on == ["catalog"]


def test_without_an_object_store_block_the_bundled_provider_stays() -> None:
    services = _expand_with_config([MINIO, MINIO_SETUP, ENGINE], {"name": "p"})
    assert {"minio", "minio-setup"} <= set(services) and "bucket" not in services
    assert services["engine"].depends_on == ["catalog", "minio"]


@pytest.mark.parametrize(
    ("enabled", "disabled", "running"),
    [
        (["other-store"], [], "other-store"),
        (["minio", "other-store"], [], "minio"),
        # Disabling wins over enabling.
        (["other-store"], ["other-store"], "minio"),
        ([], [], "minio"),
    ],
)
def test_enabling_one_object_store_puts_it_in_the_bundled_ones_place(
    enabled: list[str], disabled: list[str], running: str
) -> None:
    other = ServiceDefinition(
        name="other-store",
        description="",
        provides={"object_store": {"endpoint": "http://other:9", "access_key": "k"}},
    )
    services = _expand_with_config(
        [MINIO, MINIO_SETUP, ENGINE],
        {"services": {"enabled": enabled, "disabled": disabled}},
        available=(MINIO, MINIO_SETUP, other, ENGINE, CATALOG),
    )
    assert services["engine"].depends_on == ["catalog", running]
    assert ("minio" in services) == (running == "minio")
    assert ("minio-setup" in services) == (running == "minio")


def test_the_api_container_gets_the_selected_stores_address_and_keys() -> None:
    from phlo.plugins.discovery.services import ServiceDiscovery

    installed = ServiceDiscovery().discover()
    api = installed.get("phlo-api")
    if api is None or not {"minio", "rustfs"} <= set(installed):
        pytest.skip("phlo-api or an object store is not installed")  # reason: optional packages
    services = _expand_with_config(
        [api], {"services": {"enabled": ["rustfs"]}}, available=installed.values()
    )
    bound = services["phlo-api"]
    assert "minio" not in services
    assert "rustfs" in bound.compose["environment"]["ICEBERG_S3_ENDPOINT"]
    assert bound.secret_env["variables"]["ICEBERG_S3_SECRET_KEY"].startswith("${RUSTFS_SECRET_KEY")
    assert "ICEBERG_S3_SECRET_KEY" not in bound.compose["environment"]


def test_an_object_store_provider_that_is_not_installed_fails_closed() -> None:
    config = {"object_store": {"provider": "nope", "location": "s3://x"}}
    with pytest.raises(ServiceRoleError, match="object_store.provider is 'nope'.*minio"):
        _expand_with_config([MINIO, ENGINE], config)


def test_an_external_service_declares_no_container() -> None:
    with pytest.raises(ValueError, match="external service"):
        ServiceDefinition(name="x", description="", external=True, image="alpine")


def test_compose_renders_no_container_for_an_external_provider(tmp_path) -> None:
    from phlo.plugins.compose.generator import ComposeGenerator

    services = list(_expand_with_config([MINIO, ENGINE], OUTSIDE).values())

    class _Discovery:
        def discover(self):
            return {service.name: service for service in services}

        def resolve_dependencies(self, items):
            return items

        def get_service(self, name):
            return self.discover().get(name)

    import yaml

    rendered = yaml.safe_load(
        ComposeGenerator(_Discovery(), host_identity=(1000, 1000)).generate_compose(
            services, tmp_path
        )
    )
    assert "bucket" not in rendered["services"]
    assert "engine" in rendered["services"]


PORTABLE = ServiceDefinition(
    name="portable",
    description="reads keys only some kinds of store have",
    requires=["object_store"],
    compose={
        "environment": {
            "ENDPOINT": "{{object_store.endpoint}}",
            "REGION": "{{object_store.region?}}",
            "PROJECT": "{{object_store.project?}}",
        },
        "configs": [
            {"source": "portable-key", "target": "{{object_store.key_file?}}"},
            {"source": "portable-s3", "target": "/run/s3"},
        ],
    },
    configs={
        "portable-key": {"content": "{{object_store.key?}}"},
        "portable-s3": {"content": "id = {{object_store.access_key?}}\n"},
    },
    env_vars={"PORTABLE_REGION": {"default": "{{object_store.region?}}"}},
)
KEYED = ServiceDefinition(
    name="keyed",
    description="a store with a key file instead of S3 keys",
    default=True,
    provides={
        "object_store": {
            "endpoint": "https://store.example",
            "project": "p",
            "key_file": "/run/secrets/key",
            "key": "${KEY:?set it}",
        }
    },
)


def test_optional_keys_the_provider_lacks_leave_their_settings_out() -> None:
    [bound] = [
        service
        for service in ServiceManifestResolver.expand_dependencies(
            [PORTABLE], available_services=[KEYED, PORTABLE]
        )
        if service.name == "portable"
    ]
    assert bound.compose["environment"] == {"ENDPOINT": "https://store.example", "PROJECT": "p"}
    # A definition whose content needs a missing key goes whole, with its mount.
    assert set(bound.configs) == {"portable-key"}
    assert bound.compose["configs"] == [{"source": "portable-key", "target": "/run/secrets/key"}]
    assert bound.configs["portable-key"]["content"] == "${KEY:?set it}"
    assert "PORTABLE_REGION" not in bound.env_vars


def test_optional_keys_the_provider_declares_are_filled_in() -> None:
    bound = _expand([PORTABLE, MINIO])["portable"]
    assert bound.compose["environment"] == {"ENDPOINT": "http://minio:9000"}
    assert bound.configs["portable-s3"]["content"] == "id = ${MINIO_USER:-minio}\n"
    assert bound.compose["configs"] == [{"source": "portable-s3", "target": "/run/s3"}]


def test_a_required_key_the_provider_lacks_still_fails() -> None:
    strict = replace(
        PORTABLE, name="strict", compose={"environment": {"R": "{{object_store.region}}"}}
    )
    with pytest.raises(ServiceRoleError, match="does not declare 'region'"):
        ServiceManifestResolver.expand_dependencies([strict], available_services=[KEYED, strict])


@pytest.mark.parametrize(
    ("enabled", "stores"),
    [
        ([], {"minio"}),
        (["rustfs"], {"rustfs"}),
        (["minio"], {"minio"}),
        # Two stores switched on is a project running both: the default stays bound.
        (["minio", "rustfs"], {"minio", "rustfs"}),
    ],
)
def test_enabling_an_object_store_puts_it_in_place_of_the_bundled_one(
    enabled: list[str], stores: set[str]
) -> None:
    by_name = {service.name: service for service in AVAILABLE}
    services = [ENGINE, MINIO, *(by_name[name] for name in enabled if name != "minio")]
    kept, _ = _apply_configured_roles(services, by_name, (), {"services": {"enabled": enabled}})
    assert {service.name for service in kept if "object_store" in service.provides} == stores


@pytest.mark.parametrize(
    ("enabled", "selected"),
    [([], "false"), (["rustfs"], "true"), (["minio"], "true"), (["minio", "rustfs"], "false")],
)
def test_consumers_are_told_whether_the_project_chose_the_store(
    enabled: list[str], selected: str
) -> None:
    """A lake that may stay on disk must not move into a store the stack merely includes."""
    lake = ServiceDefinition(
        name="lake",
        description="",
        uses=["object_store"],
        compose={"environment": {"CHOSEN": "{{object_store.selected}}"}},
    )
    services = ServiceManifestResolver.expand_dependencies(
        [lake, MINIO, *([RUSTFS] if "rustfs" in enabled else [])],
        available_services=[*AVAILABLE, lake],
        project_config={"services": {"enabled": enabled}},
    )
    (bound,) = [service for service in services if service.name == "lake"]
    assert bound.compose["environment"]["CHOSEN"] == selected


def test_a_service_runs_in_every_profile_of_what_needs_it(tmp_path) -> None:
    """Compose refuses a stack where a running service needs one whose profile is off."""
    import yaml

    from phlo.plugins.compose.generator import ComposeGenerator

    def service(name: str, profile: str | None, *needs: str) -> ServiceDefinition:
        return ServiceDefinition(
            name=name,
            description=name,
            category="core",
            image=f"{name}:1",
            profile=profile,
            depends_on=list(needs),
        )

    stack = [
        service("charts", None, "api"),
        service("api", "api", "keys"),
        service("keys", "api"),
        service("logs", "seen", "store"),
        service("store", "kept"),
    ]

    class _Discovery:
        def resolve_dependencies(self, services):
            return services

        def get_service(self, name):
            return next(one for one in stack if one.name == name)

    rendered = yaml.safe_load(
        ComposeGenerator(_Discovery(), host_identity=(1000, 1000)).generate_compose(stack, tmp_path)
    )["services"]
    assert {name: config.get("profiles") for name, config in rendered.items()} == {
        "charts": None,
        "api": None,
        "keys": None,
        "logs": ["seen"],
        "store": ["kept", "seen"],
    }
