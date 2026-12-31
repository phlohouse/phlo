"""OpenMetadata generated service contracts.

Pins every bundled image (server, MySQL setup, Elasticsearch) to a
version plus digest and rejects build sections, so generated definitions
stay reproducible and never drift to floating tags.
"""

from importlib import resources

import yaml

from phlo_openmetadata.plugin import OpenMetadataServicePlugin


def test_openmetadata_uses_pinned_upstream_server_image() -> None:
    definition = OpenMetadataServicePlugin().service_definition

    assert definition["image"] == (
        "docker.io/openmetadata/server:2.1.2@"
        "sha256:0a9eebfc52f076373d3e4b2fb7cc9986b638f0ee3d75a2ef532ee3eee2ced515"
    )
    assert "build" not in definition
    assert "OPENMETADATA_VERSION" not in definition["env_vars"]


def test_openmetadata_mysql_uses_pinned_upstream_database_image() -> None:
    raw = resources.files("phlo_openmetadata").joinpath("openmetadata-mysql-setup.yaml").read_text()
    definition = yaml.safe_load(raw)
    assert definition["image"] == (
        "docker.io/openmetadata/db:2.1.2@"
        "sha256:8f71d0e918034993de994627badceb98237acf392c5c898dafe4b89d6c4e8f83"
    )
    assert "build" not in definition


def test_openmetadata_setup_uses_the_pinned_upstream_server_image() -> None:
    raw = resources.files("phlo_openmetadata").joinpath("openmetadata-setup.yaml").read_text()
    definition = yaml.safe_load(raw)

    assert definition["image"] == (
        "docker.io/openmetadata/server:2.1.2@"
        "sha256:0a9eebfc52f076373d3e4b2fb7cc9986b638f0ee3d75a2ef532ee3eee2ced515"
    )
    assert "build" not in definition


def test_openmetadata_elasticsearch_uses_pinned_upstream_image() -> None:
    raw = (
        resources.files("phlo_openmetadata")
        .joinpath("openmetadata-elasticsearch-setup.yaml")
        .read_text()
    )
    definition = yaml.safe_load(raw)

    assert definition["image"] == (
        "docker.elastic.co/elasticsearch/elasticsearch:9.6.0@"
        "sha256:af6b869f3145a0f58406a780a6a212e50f54ab52f7eee94b402790d45858cb17"
    )
    assert "build" not in definition
    assert not definition.get("files")
