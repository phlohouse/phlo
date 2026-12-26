"""The Kafka client, topic hook and checkpoint lookup against confluent-kafka's real API."""

from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

import pytest
from phlo.capabilities.interfaces import SourceOffsetRange
from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import ResourceSpec
from phlo.exceptions import PhloConfigError

from phlo_kafka import checkpoints, hooks
from phlo_kafka import resource as kafka_resource
from phlo_kafka.local_checkpoints import LocalIngestionCheckpointStore
from phlo_kafka.resource import KafkaResource
from phlo_kafka.settings import KafkaSettings


class _Admin:
    def __init__(self, config: dict, *, topics: dict | None = None, fail: bool = False) -> None:
        self.config = config
        self.topics = {} if topics is None else topics
        self.fail = fail
        self.created: list = []

    def list_topics(self, timeout=None):
        if self.fail:
            raise RuntimeError("broker down")
        return SimpleNamespace(topics=self.topics)

    def poll(self, timeout=None): ...

    def create_topics(self, new_topics):
        self.created.extend(new_topics)
        return {
            topic.topic: SimpleNamespace(result=lambda timeout=None: None) for topic in new_topics
        }


class _NewTopic:
    def __init__(self, topic, *, num_partitions, replication_factor, config):
        self.topic = topic
        self.num_partitions = num_partitions
        self.replication_factor = replication_factor
        self.config = config


@pytest.fixture
def confluent(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Install a confluent_kafka shaped like the real one: AdminClient lives in .admin."""
    state = SimpleNamespace(admins=[], fail=False, consumer=None)
    package = ModuleType("confluent_kafka")
    admin = ModuleType("confluent_kafka.admin")

    def admin_client(config):
        client = _Admin(config, fail=state.fail)
        state.admins.append(client)
        return client

    admin.AdminClient = admin_client
    admin.NewTopic = _NewTopic
    package.admin = admin
    package.Consumer = lambda config: state.consumer
    monkeypatch.setitem(sys.modules, "confluent_kafka", package)
    monkeypatch.setitem(sys.modules, "confluent_kafka.admin", admin)
    return state


def test_health_check_uses_the_admin_client(confluent) -> None:
    assert KafkaResource("broker:9092").health_check() is True
    config = confluent.admins[0].config
    assert (config["bootstrap.servers"], config["security.protocol"]) == (
        "broker:9092",
        "PLAINTEXT",
    )


def test_health_check_reports_an_unreachable_broker(confluent) -> None:
    confluent.fail = True
    assert KafkaResource("broker:9092").health_check() is False


def test_consume_fails_when_the_broker_does_not_answer(confluent) -> None:
    """An unreachable broker must not look like an empty topic."""

    class _Consumer:
        closed = False

        def list_topics(self, timeout=None):
            raise RuntimeError("Local: Broker transport failure")

        def poll(self, timeout=None): ...

        def subscribe(self, topics):
            pass

        def close(self):
            self.closed = True

    confluent.consumer = _Consumer()
    with pytest.raises(RuntimeError, match="did not respond"):
        KafkaResource("broker:9092").consume(topic_pattern="orders", group_id="g", max_records=10)
    assert confluent.consumer.closed


def test_init_topics_creates_the_compacted_checkpoint_topic(confluent) -> None:
    settings = SimpleNamespace(kafka_checkpoint_topic="checkpoints", kafka_retention_ms=1000)

    assert hooks.init_topics(resource=KafkaResource("broker:9092"), settings=settings) == 0

    [created] = confluent.admins[0].created
    assert (created.topic, created.num_partitions, created.replication_factor) == (
        "checkpoints",
        1,
        1,
    )
    assert created.config == {"retention.ms": "1000", "cleanup.policy": "compact"}


def test_the_broker_port_is_not_the_host_published_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """KAFKA_PORT is the host port; inside the network the broker listens on 9092."""
    monkeypatch.setenv("KAFKA_PORT", "10021")
    monkeypatch.setattr("phlo.config.network.socket.gethostbyname", lambda host: "10.0.0.2")

    assert KafkaSettings().bootstrap_servers() == "kafka:9092"


def test_the_host_falls_back_to_the_published_port(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    def unresolvable(host):
        raise socket.gaierror(host)

    monkeypatch.setenv("KAFKA_PORT", "10021")
    monkeypatch.setattr("phlo.config.network.socket.gethostbyname", unresolvable)

    assert KafkaSettings().bootstrap_servers() == "localhost:10021"


class _Store:
    def claim(self, **_kwargs): ...
    def record_snapshot(self, **_kwargs): ...
    def commit(self, **_kwargs): ...
    def fail(self, **_kwargs): ...
    def latest_committed(self, **_kwargs): ...
    def find_by_idempotency_key(self, **_kwargs): ...
    def list_open(self, **_kwargs): ...


def test_the_checkpoint_store_is_the_registered_resource(monkeypatch: pytest.MonkeyPatch) -> None:
    """phlo-postgres registers the store as the ingestion_checkpoints resource."""
    registry = CapabilityRegistry()
    store = _Store()
    registry.register("resource", ResourceSpec(name="postgres", resource=object()))
    registry.register("resource", ResourceSpec(name="ingestion_checkpoints", resource=store))
    monkeypatch.setattr(checkpoints, "get_capability_registry", lambda: registry)

    assert checkpoints.resolve_checkpoint_store() is store


def test_without_a_registered_store_checkpoints_stay_in_the_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setattr(checkpoints, "get_capability_registry", lambda: CapabilityRegistry())
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    batch = [SourceOffsetRange("orders", 0, 5, 9)]

    def claim():
        return checkpoints.resolve_checkpoint_store().claim(
            source_id="s", target_table="raw.t", ranges=batch, idempotency_key="k"
        )

    first = claim()
    store = checkpoints.resolve_checkpoint_store()
    store.fail(checkpoint_id=first.checkpoint_id, reason="stage failed")
    assert claim().failure_reason == "stage failed"
    with pytest.raises(ValueError, match="no audited snapshot"):
        store.commit(checkpoint_id=first.checkpoint_id)
    store.record_snapshot(checkpoint_id=first.checkpoint_id, snapshot_id="17")
    assert [item.snapshot_id for item in store.list_open(source_id="s")] == ["17"]
    store.commit(checkpoint_id=first.checkpoint_id)

    again = claim()
    assert (again.checkpoint_id, again.status, again.ranges) == (
        first.checkpoint_id,
        "committed",
        tuple(batch),
    )
    assert store.latest_committed(source_id="s", target_table="raw.t") == again
    assert store.find_by_idempotency_key(idempotency_key="k") == again
    assert store.list_open(source_id="s") == []
    assert (tmp_path / ".phlo/state/kafka/checkpoints.sqlite").is_file()
    with pytest.raises(ValueError, match="not open"):
        store.fail(checkpoint_id=first.checkpoint_id, reason="late")


def test_a_puddle_without_a_database_keeps_checkpoints_in_the_project(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """A puddle installs phlo-postgres, but has no database until a service needs one."""
    registry = CapabilityRegistry()
    store = _Store()
    registry.register("resource", ResourceSpec(name="ingestion_checkpoints", resource=store))
    monkeypatch.setattr(checkpoints, "get_capability_registry", lambda: registry)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    (tmp_path / "phlo.yaml").write_text("name: shop\ninfrastructure:\n  container_backend: none\n")

    assert isinstance(checkpoints.resolve_checkpoint_store(), LocalIngestionCheckpointStore)

    monkeypatch.setenv("POSTGRES_PASSWORD", "made-by-services-add")
    assert checkpoints.resolve_checkpoint_store() is store

    monkeypatch.delenv("POSTGRES_PASSWORD")
    lake = tmp_path / "lake"
    lake.mkdir()
    (lake / "phlo.yaml").write_text("name: shop\n")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(lake))
    assert checkpoints.resolve_checkpoint_store() is store


def test_a_checkpoint_resource_of_another_kind_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = CapabilityRegistry()
    registry.register("resource", ResourceSpec(name="ingestion_checkpoints", resource=object()))
    monkeypatch.setattr(checkpoints, "get_capability_registry", lambda: registry)

    with pytest.raises(PhloConfigError, match="no ingestion checkpoint store"):
        checkpoints.resolve_checkpoint_store()


def test_an_outside_broker_gets_the_name_password_and_certificate(tmp_path) -> None:
    (tmp_path / "ca.pem").write_text("certificate")
    settings = KafkaSettings(
        kafka_bootstrap_servers="a.example:9093,b.example:9093",
        kafka_security_protocol="SASL_SSL",
        kafka_sasl_mechanism="SCRAM-SHA-512",
        kafka_sasl_username="phlo",
        kafka_sasl_password="pw",
        kafka_ssl_ca_location=str(tmp_path / "ca.pem"),
    )
    assert settings.client_config() == {
        "bootstrap.servers": "a.example:9093,b.example:9093",
        "security.protocol": "SASL_SSL",
        "sasl.mechanism": "SCRAM-SHA-512",
        "sasl.username": "phlo",
        "sasl.password": "pw",
        "ssl.ca.location": str(tmp_path / "ca.pem"),
    }
    assert "pw" not in repr(settings)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"kafka_security_protocol": "SASL_SSL", "kafka_sasl_username": "u"}, "is not set"),
        ({"kafka_sasl_username": "u", "kafka_sasl_password": "p"}, "does not sign in"),
        ({"kafka_ssl_ca_location": "ca.pem"}, "does not encrypt"),
        (
            {"kafka_security_protocol": "SSL", "kafka_ssl_certificate_location": "me.pem"},
            "Only one of",
        ),
        ({"kafka_security_protocol": "SSL", "kafka_ssl_ca_location": "gone.pem"}, "no such file"),
    ],
)
def test_sign_in_settings_that_contradict_each_other_are_refused(values, message) -> None:
    with pytest.raises(PhloConfigError, match=message):
        KafkaSettings(**values).client_config()


def test_health_check_reports_settings_that_cannot_connect(confluent, monkeypatch) -> None:
    settings = KafkaSettings(kafka_security_protocol="SASL_SSL")
    monkeypatch.setattr(kafka_resource, "get_settings", lambda: settings)
    assert KafkaResource("broker:9092").health_check() is False


def test_a_refused_password_is_named(confluent) -> None:
    class _Refused(_Admin):
        def list_topics(self, timeout=None):
            raise RuntimeError("Local: Broker transport failure")

        def poll(self, timeout=None):
            reason = "SASL authentication error: Authentication failed"
            self.config["error_cb"](SimpleNamespace(str=lambda: reason))

    sys.modules["confluent_kafka.admin"].AdminClient = _Refused
    with pytest.raises(RuntimeError, match="did not respond: SASL authentication error"):
        KafkaResource("broker:9093").topics()


class _Message:
    def __init__(self, offset, value=None, error=None):
        self._offset, self._value, self._error = offset, value, error

    def topic(self):
        return "orders"

    def partition(self):
        return 0

    def offset(self):
        return self._offset

    def value(self):
        return self._value

    def error(self):
        return self._error


class _Feed:
    def __init__(self, *messages):
        self.messages = list(messages)

    def subscribe(self, topics): ...
    def list_topics(self, timeout=None): ...
    def close(self): ...

    def poll(self, timeout=None):
        return self.messages.pop(0) if self.messages else None


def test_consume_keeps_offsets_of_messages_that_hold_no_row(confluent) -> None:
    confluent.consumer = _Feed(
        _Message(5, b'{"id": 1}'), _Message(6, None), _Message(7, b"oops"), _Message(8, b"[1]")
    )
    batch = KafkaResource("b:1").consume(topic_pattern="orders", group_id="g", max_records=10)
    assert batch.records == [{"id": 1}]
    assert [(m.offset, m.value) for m in batch.unreadable] == [(7, b"oops"), (8, b"[1]")]
    [offsets] = batch.ranges
    assert (offsets.start_offset, offsets.end_offset) == (5, 9)


def test_consume_fails_on_a_topic_kafka_cannot_read(confluent) -> None:
    """A misspelled topic must not look like a topic without new messages."""
    confluent.consumer = _Feed(_Message(0, error="Unknown topic or partition"))
    with pytest.raises(RuntimeError, match="could not read ordres.*Unknown topic"):
        KafkaResource("b:1").consume(topic_pattern="ordres", group_id="g", max_records=10)


@pytest.mark.parametrize(("error", "unsent"), [("message too large", 0), (None, 1)])
def test_dead_letters_the_broker_did_not_take_are_an_error(confluent, error, unsent) -> None:
    class _Producer:
        def __init__(self, config): ...

        def produce(self, topic, *, value, on_delivery, headers=None):
            if not unsent:
                on_delivery(error, None)

        def poll(self, timeout): ...

        def flush(self, timeout):
            return unsent

    sys.modules["confluent_kafka"].Producer = _Producer
    with pytest.raises(RuntimeError, match="did not take 1 of 1"):
        KafkaResource("b:1").dead_letter_sink("orders.dlq", [{"id": 1}])
