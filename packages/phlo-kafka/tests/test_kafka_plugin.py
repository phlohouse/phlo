"""Tests for the Kafka service definition and plugin registrations."""

from __future__ import annotations

from phlo_kafka.plugin import KafkaAssetProvider, KafkaIngestionProvider, KafkaServicePlugin
from phlo_kafka.resource_provider import KafkaResourceProvider


def test_service_definition_is_digest_pinned_and_kraft() -> None:
    plugin = KafkaServicePlugin()
    definition = plugin.service_definition
    assert definition["name"] == "kafka"
    assert definition["default"] is False
    assert definition["image"].startswith("apache/kafka:4.4.0@sha256:")
    environment = definition["compose"]["environment"]
    assert environment["KAFKA_PROCESS_ROLES"] == "broker,controller"
    assert "KAFKA_CONTROLLER_QUORUM_VOTERS" in environment


def test_kafka_writes_events_to_its_volume() -> None:
    """Otherwise they go with the container, which every upgrade replaces."""
    compose = KafkaServicePlugin().service_definition["compose"]
    assert f"kafka-data:{compose['environment']['KAFKA_LOG_DIRS']}" in compose["volumes"]


def test_resource_provider_exposes_kafka_client() -> None:
    provider = KafkaResourceProvider()
    resources = provider.get_resources()
    assert resources[0].name == "kafka"


def test_ingestion_provider_wires_decorator_and_retriever() -> None:
    from phlo_kafka.assets import get_kafka_assets, phlo_kafka_consumer

    provider = KafkaIngestionProvider()
    assert provider.get_decorator() is phlo_kafka_consumer
    assert provider.get_asset_retriever() is get_kafka_assets


def test_asset_provider_starts_empty() -> None:
    provider = KafkaAssetProvider()
    provider.clear_registries()
    assert list(provider.get_assets()) == []
