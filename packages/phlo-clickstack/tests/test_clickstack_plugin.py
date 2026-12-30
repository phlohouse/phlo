"""Tests for the ClickStack service plugin.

Covers service definition metadata, pinned upstream images, and CLI rejection
of commands without an initialized .phlo directory.
"""

from pathlib import Path

import pytest
from click.testing import CliRunner

from phlo_clickstack.cli import clickstack_group
from phlo_clickstack.plugin import ClickStackServicePlugin


def test_clickstack_service_definition() -> None:
    """Validate ClickStack service definition defaults."""
    plugin = ClickStackServicePlugin()
    defn = plugin.service_definition

    assert defn["name"] == "clickstack"
    assert defn["profile"] == "observability"
    assert "${CLICKSTACK_PORT:-18080}:8080" in defn["compose"]["ports"]
    assert "${CLICKSTACK_HTTP_PORT:-18123}:8123" in defn["compose"]["ports"]
    assert "${CLICKSTACK_NATIVE_PORT:-19002}:9000" in defn["compose"]["ports"]
    assert "${CLICKSTACK_OTLP_GRPC_PORT:-14317}:4317" in defn["compose"]["ports"]
    assert "${CLICKSTACK_OTLP_HTTP_PORT:-14318}:4318" in defn["compose"]["ports"]
    assert "clickstack-data:/var/lib/clickhouse" in defn["compose"]["volumes"]
    assert "clickstack-accounts:/data/db" in defn["compose"]["volumes"]
    assert "./volumes/clickstack:/var/lib/clickhouse" not in defn["compose"]["volumes"]


def test_a_sign_in_ends_on_the_address_that_the_browser_can_open() -> None:
    """The image's own default is the port inside the container, where a browser finds nothing."""
    defn = ClickStackServicePlugin().service_definition

    assert defn["compose"]["environment"]["FRONTEND_URL"] == (
        "${CLICKSTACK_PUBLIC_URL:-http://localhost:${CLICKSTACK_PORT:-18080}}"
    )


def test_clickstack_is_ready_only_when_it_takes_telemetry() -> None:
    """The page answers first, and what is sent before the collector listens is lost."""
    healthcheck = ClickStackServicePlugin().service_definition["compose"]["healthcheck"]["test"]

    assert healthcheck[-2:] == ["http://127.0.0.1:8080", "http://127.0.0.1:13133"]


def test_clickstack_accepts_telemetry_from_the_first_start() -> None:
    """The collector only listens at boot when the image is given an ingestion key."""
    defn = ClickStackServicePlugin().service_definition

    assert defn["env_vars"]["CLICKSTACK_INGESTION_API_KEY"]["secret"] is True
    assert "INGESTION_API_KEY" in defn["secret_env"]["variables"]
    assert "INGESTION_API_KEY" not in defn["compose"]["environment"]
    telemetry = defn["client_settings"]["telemetry"]
    assert telemetry["environment"] == {
        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://clickstack:4317",
        "OTEL_LOGS_EXPORTER": "otlp",
        "PHLO_LOG_EXPORT_LEVEL": "INFO",
    }
    assert telemetry["secret_env"]["OTEL_EXPORTER_OTLP_HEADERS"].startswith(
        "authorization=${CLICKSTACK_INGESTION_API_KEY:?"
    )


def test_clickstack_replaces_the_published_accounts_with_a_generated_reader() -> None:
    defn = ClickStackServicePlugin().service_definition
    users = (Path(__file__).parents[1] / "src/phlo_clickstack/conf/phlo-users.xml").read_text(
        encoding="utf-8"
    )

    assert '<api remove="1"/>' in users and '<worker remove="1"/>' in users
    assert '<password from_env="CLICKSTACK_QUERY_PASSWORD"/>' in users
    assert "<readonly>1</readonly>" in users
    assert defn["env_vars"]["CLICKSTACK_QUERY_PASSWORD"]["secret"] is True
    assert (
        "./clickstack/conf/phlo-users.xml:/etc/clickhouse-server/users.d/phlo-users.xml:ro"
        in defn["compose"]["volumes"]
    )
    reader = defn["client_settings"]["observability"]
    assert reader["environment"]["CLICKSTACK_QUERY_USER"] == "phlo_reader"
    assert "CLICKSTACK_QUERY_PASSWORD" in reader["secret_env"]


def test_clickstack_uses_pinned_upstream_image() -> None:
    definition = ClickStackServicePlugin().service_definition

    assert definition["image"] == (
        "docker.io/hyperdx/hyperdx-all-in-one:2.31.0@"
        "sha256:b01cc48cb5aaf30d630865a88217c826ab86fb9828374201f6cd7c539d5beed1"
    )
    assert "build" not in definition
    assert "CLICKSTACK_IMAGE" not in definition["env_vars"]


def test_clickstack_plugin_metadata() -> None:
    """Validate ClickStack plugin metadata."""
    plugin = ClickStackServicePlugin()
    meta = plugin.metadata

    assert meta.name == "clickstack"
    assert "observability" in meta.tags


def test_clickstack_query_rejects_partial_phlo_directory(monkeypatch, tmp_path) -> None:
    """Logging-created .phlo directories are not initialized service projects."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo" / "logs").mkdir(parents=True)
    monkeypatch.setattr("phlo_clickstack.cli._require_container_backend", lambda: None)

    result = CliRunner().invoke(clickstack_group, ["query", "SELECT 1"])

    assert result.exit_code != 0
    assert "phlo services have not been initialized" in result.output
    assert "Missing: .phlo/docker-compose.yml" in result.output
    assert "Run: phlo services init" in result.output


def test_every_public_name_of_the_package_still_resolves() -> None:
    """Read all exported names through the package root, not only its submodules."""
    import phlo_clickstack

    assert set(phlo_clickstack.__all__) == set(phlo_clickstack._EXPORTS)
    for name in phlo_clickstack.__all__:
        assert getattr(phlo_clickstack, name) is not None
        assert name in dir(phlo_clickstack)
    with pytest.raises(AttributeError):
        _ = phlo_clickstack.not_a_name  # type: ignore[attr-defined]  # reason: checks the miss
