"""Tests for the Nessie service plugin.

Verifies the service definition (pinned upstream image, no local build) and
that NessieResourceProvider registers a single versioned catalogue capability
supporting refs and promotion.
"""

from phlo.capabilities import CapabilitySupport

from phlo_nessie.plugin import NessieServicePlugin
from phlo_nessie.resource import NessieResource
from phlo_nessie.resource_provider import NessieResourceProvider


def test_nessie_service_definition():
    """Validate Nessie service definition fields."""

    plugin = NessieServicePlugin()
    service_definition = plugin.service_definition

    assert service_definition["name"] == "nessie"
    assert service_definition["category"] == "core"


def test_nessie_service_uses_pinned_upstream_image() -> None:
    definition = NessieServicePlugin().service_definition

    assert definition["image"] == (
        "ghcr.io/projectnessie/nessie:0.110.2@"
        "sha256:ddf3938c4f381f8ac90b04b2db13e68136212fafa4575eecdc65f5eba6d557d6"
    )
    assert "build" not in definition
    assert "NESSIE_VERSION" not in definition["env_vars"]
    assert not definition.get("files")


def test_nessie_jdbc_schema_does_not_follow_the_database_user() -> None:
    definition = NessieServicePlugin().service_definition

    assert definition["compose"]["environment"]["QUARKUS_DATASOURCE_JDBC_URL"] == (
        "jdbc:postgresql://postgres:5432/${POSTGRES_DB:-phlo}"
        "?currentSchema=${NESSIE_JDBC_SCHEMA:-public}"
    )
    assert definition["env_vars"]["NESSIE_JDBC_SCHEMA"]["default"] == "public"


def test_nessie_resource_provider_registers_catalog_capability() -> None:
    """Nessie should register as a versioned catalogue capability."""
    provider = NessieResourceProvider()

    resources = provider.get_resources()
    catalogs = provider.get_catalogs()

    assert len(resources) == 1
    assert resources[0].name == "catalog_versioning"
    assert isinstance(resources[0].resource, NessieResource)

    assert len(catalogs) == 1
    assert catalogs[0].name == "nessie"
    assert isinstance(catalogs[0].provider, NessieResource)
    assert catalogs[0].support == CapabilitySupport(
        supports_refs=True,
        supports_promote=True,
    )
