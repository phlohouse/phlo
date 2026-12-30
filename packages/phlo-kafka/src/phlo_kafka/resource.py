"""Kafka client resource with lazy ``confluent-kafka`` import.

The Kafka client is optional infrastructure: imports resolve only when a
consumer asset actually runs, so unit tests and plugin discovery never
require the compiled dependency. ``confluent-kafka`` is a dependency of phlo-kafka.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import SourceOffsetRange
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

from phlo_kafka.settings import get_settings

if TYPE_CHECKING:
    from collections.abc import Sequence

_CONSUME_POLL_TIMEOUT_SECONDS = 5.0
_BROKER_TIMEOUT_SECONDS = 10.0

logger = get_logger(__name__)


@dataclass(frozen=True)
class UnreadableMessage:
    """A message whose value is not a JSON object, kept as it came."""

    topic: str
    partition: int
    offset: int
    value: bytes
    reason: str


@dataclass(frozen=True)
class ConsumedBatch:
    """One polled batch: its records, the offsets they came from, and what could not be read."""

    records: list[dict[str, Any]]
    ranges: list[SourceOffsetRange]
    unreadable: list[UnreadableMessage] = field(default_factory=list)


def _record(value: bytes) -> tuple[dict[str, Any] | None, str]:
    """A message's JSON object, or None and why its value is not one."""
    try:
        record = json.loads(value)
    except ValueError as exc:
        return None, f"not JSON: {exc}"
    if not isinstance(record, dict):
        return None, f"a JSON {type(record).__name__}, not an object"
    return record, ""


class KafkaResource:
    """Consumer/producer/admin facade over confluent-kafka."""

    def __init__(self, bootstrap_servers: str | None = None) -> None:
        self._bootstrap_servers = bootstrap_servers
        self._broker_errors: list[str] = []

    @property
    def bootstrap_servers(self) -> str:
        return self._bootstrap_servers or get_settings().bootstrap_servers()

    def _client_config(self) -> dict[str, Any]:
        return {
            **get_settings().client_config(),
            "bootstrap.servers": self.bootstrap_servers,
            # A refused password or certificate is only told here; calls just time out.
            "error_cb": lambda error: self._broker_errors.append(error.str()),
            # The client repeats the same line on stderr many times a second.
            "log_level": 2,
        }

    def _ask_broker(self, client: Any) -> Any:
        """The broker's metadata. Raises: RuntimeError with the reason when it gives none."""
        self._broker_errors.clear()
        try:
            return client.list_topics(timeout=_BROKER_TIMEOUT_SECONDS)
        except Exception as exc:
            client.poll(0)
            reason = self._broker_errors[0] if self._broker_errors else exc
            raise RuntimeError(
                f"Kafka broker {self.bootstrap_servers} did not respond: {reason}"
            ) from exc

    def topics(self) -> list[str]:
        """The names of the broker's topics. Raises: RuntimeError when it does not answer."""
        return sorted(self._ask_broker(self.admin()).topics)

    def _require_confluent(self) -> Any:
        try:
            # reason: the client loads its native library on import; keep it off module import.
            import confluent_kafka  # noqa: PLC0415
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise RuntimeError(
                "confluent-kafka is required for Kafka ingestion; reinstall phlo-kafka"
            ) from exc
        return confluent_kafka

    def admin(self) -> Any:
        """Create an admin client for topic metadata and topic creation."""
        self._require_confluent()
        from confluent_kafka.admin import AdminClient

        return AdminClient(self._client_config())

    def consumer(self, *, group_id: str, auto_offset_reset: str = "earliest") -> Any:
        """Create a consumer with manual commit semantics."""
        confluent_kafka = self._require_confluent()
        return confluent_kafka.Consumer(
            {
                **self._client_config(),
                "group.id": group_id,
                "auto.offset.reset": auto_offset_reset,
                "enable.auto.commit": False,
            }
        )

    def producer(self) -> Any:
        """Create a producer for dead-letter routing."""
        confluent_kafka = self._require_confluent()
        return confluent_kafka.Producer(self._client_config())

    def consume(
        self,
        *,
        topic_pattern: str,
        group_id: str,
        max_records: int,
    ) -> ConsumedBatch:
        """Poll one batch of records and return them with their offset ranges.

        A message with no value is a deletion marker: it holds no row, so only its
        offset is kept. A message that is not a JSON object is returned apart, for
        the dead-letter topic.

        Offsets are never committed here: the consumer asset commits only
        after the checkpoint is audited and promoted.
        """
        self._require_confluent()
        consumer = self.consumer(group_id=group_id)
        consumer.subscribe([topic_pattern])
        records: list[dict[str, Any]] = []
        unreadable: list[UnreadableMessage] = []
        read = markers = 0
        ranges: dict[tuple[str, int], SourceOffsetRange] = {}
        try:
            # poll() returns None both for an empty topic and for a broker it
            # cannot reach, so confirm the broker answers before reading an
            # empty poll as "no new records".
            self._ask_broker(consumer)
            while read < max_records:
                message = consumer.poll(timeout=_CONSUME_POLL_TIMEOUT_SECONDS)
                if message is None:
                    break
                if message.error():
                    raise RuntimeError(f"Kafka could not read {topic_pattern}: {message.error()}")
                read += 1
                value = message.value()
                if value is None:
                    markers += 1
                else:
                    record, reason = _record(value)
                    if record is not None:
                        records.append(record)
                    else:
                        unreadable.append(
                            UnreadableMessage(
                                message.topic(),
                                message.partition(),
                                message.offset(),
                                value,
                                reason,
                            )
                        )
                key = (message.topic(), message.partition())
                offset = message.offset()
                existing = ranges.get(key)
                if existing is None:
                    ranges[key] = SourceOffsetRange(
                        topic=message.topic(),
                        partition=message.partition(),
                        start_offset=offset,
                        end_offset=offset + 1,
                    )
                else:
                    ranges[key] = SourceOffsetRange(
                        topic=existing.topic,
                        partition=existing.partition,
                        start_offset=existing.start_offset,
                        end_offset=offset + 1,
                    )
        finally:
            consumer.close()
        if markers:
            logger.info("kafka_deletion_markers_skipped", topic=topic_pattern, messages=markers)
        return ConsumedBatch(records, list(ranges.values()), unreadable)

    def commit_offsets(self, ranges: list[SourceOffsetRange], *, group_id: str) -> None:
        """Commit consumed consumer-group offsets after checkpoint promotion."""
        self._require_confluent()
        from confluent_kafka import TopicPartition

        consumer = self.consumer(group_id=group_id)
        try:
            consumer.commit(
                offsets=[
                    TopicPartition(item.topic, item.partition, item.end_offset) for item in ranges
                ],
                asynchronous=False,
            )
        finally:
            consumer.close()

    def dead_letter_sink(
        self, topic: str, records: Sequence[dict[str, Any] | UnreadableMessage]
    ) -> int:
        """Produce records to a dead-letter topic; returns the count the broker confirmed.

        An unreadable message keeps its own bytes, with where it came from in headers.
        Raises: RuntimeError when the broker does not confirm every one.
        """
        producer = self.producer()
        errors: list[str] = []

        def delivered(error: Any, _message: Any) -> None:
            if error is not None:
                errors.append(str(error))

        for record in records:
            if isinstance(record, UnreadableMessage):
                headers = {
                    "phlo.topic": record.topic,
                    "phlo.partition": str(record.partition),
                    "phlo.offset": str(record.offset),
                    "phlo.reason": record.reason,
                }
                producer.produce(topic, value=record.value, headers=headers, on_delivery=delivered)
            else:
                producer.produce(topic, value=json.dumps(record).encode(), on_delivery=delivered)
            producer.poll(0)
        unsent = producer.flush(timeout=30)
        if errors or unsent:
            raise RuntimeError(
                f"Kafka did not take {len(errors) + unsent} of {len(records)} records for {topic}: "
                f"{errors[0] if errors else 'no answer in 30 seconds'}"
            )
        return len(records)

    def health_check(self) -> bool:
        """Return whether the broker responds to metadata requests."""
        try:
            self._ask_broker(self.admin())
            return True
        except (RuntimeError, PhloConfigError):
            logger.warning("kafka_health_check_failed", exc_info=True)
            return False
