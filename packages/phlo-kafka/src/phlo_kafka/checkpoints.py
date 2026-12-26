"""Checkpoint lifecycle adapter binding Kafka offset ranges to Phlo state.

Resolves the neutral ``IngestionCheckpointStore`` capability (backed by Phlo
Postgres, or by a file of the project without it) and identifies the complete batch, including source, destination,
consumer group and every partition's half-open offset range.
"""

from __future__ import annotations

import hashlib
import json

from phlo.capabilities.interfaces import (
    CheckpointRecord,
    IngestionCheckpointStore,
    SourceOffsetRange,
)
from phlo.capabilities.registry import get_capability_registry
from phlo.config.project import runs_without_containers
from phlo.config.project_database import project_database_url
from phlo.config.secrets import MissingSecretError
from phlo.exceptions import PhloConfigError

from phlo_kafka.local_checkpoints import LocalIngestionCheckpointStore


def idempotency_key(
    *, source_id: str, target_table: str, group_id: str, ranges: list[SourceOffsetRange]
) -> str:
    """Identify an exact batch independently of partition polling order."""
    if not ranges or any(item.start_offset >= item.end_offset for item in ranges):
        raise ValueError("Kafka checkpoints require nonempty offset ranges")
    batch = sorted(
        (item.topic, item.partition, item.start_offset, item.end_offset) for item in ranges
    )
    if len({(item.topic, item.partition) for item in ranges}) != len(ranges):
        raise ValueError("Kafka checkpoints require one range per topic partition")
    payload = json.dumps([source_id, target_table, group_id, batch], separators=(",", ":"))
    return f"kafka-batch-v2:{hashlib.sha256(payload.encode()).hexdigest()}"


CHECKPOINT_RESOURCE = "ingestion_checkpoints"


def resolve_checkpoint_store() -> IngestionCheckpointStore:
    """The ``ingestion_checkpoints`` resource that a package registers, or the project's own file.

    phlo-postgres registers one. A project without it keeps its checkpoints under
    ``.phlo/state/kafka``, as does a puddle, which has the package but no database until
    a service such as Observatory needs one.
    """
    if _has_no_database_yet():
        return LocalIngestionCheckpointStore()
    for spec in get_capability_registry().list("resource"):
        if spec.name == CHECKPOINT_RESOURCE:
            if isinstance(spec.resource, IngestionCheckpointStore):
                return spec.resource
            raise PhloConfigError(
                message=f"The resource {CHECKPOINT_RESOURCE!r} is no ingestion checkpoint store.",
                suggestions=["Remove the package that registers it, or give it another name."],
            )
    return LocalIngestionCheckpointStore()


def _has_no_database_yet() -> bool:
    if not runs_without_containers():
        return False
    try:
        project_database_url()
    except MissingSecretError:
        return True
    return False


class KafkaCheckpointAdapter:
    """Drives the claim→staged→committed checkpoint lifecycle for one source."""

    def __init__(
        self,
        *,
        source_id: str,
        group_id: str,
        store: IngestionCheckpointStore | None = None,
    ) -> None:
        self.source_id = source_id
        self.group_id = group_id
        self._store = store

    @property
    def store(self) -> IngestionCheckpointStore:
        if self._store is None:
            self._store = resolve_checkpoint_store()
        return self._store

    def claim_ranges(
        self, *, target_table: str, ranges: list[SourceOffsetRange]
    ) -> CheckpointRecord:
        """Claim consumed ranges; resuming a claimed range is a no-op."""
        key = idempotency_key(
            source_id=self.source_id,
            target_table=target_table,
            group_id=self.group_id,
            ranges=ranges,
        )
        checkpoint = self.store.claim(
            source_id=self.source_id,
            target_table=target_table,
            ranges=ranges,
            idempotency_key=key,
        )
        if (
            checkpoint.source_id != self.source_id
            or checkpoint.target_table != target_table
            or set(checkpoint.ranges) != set(ranges)
        ):
            raise ValueError("Checkpoint identity does not match the consumed batch")
        return checkpoint

    def bind_snapshot(
        self, *, checkpoint_id: str, snapshot_id: int | str, release_id: str | None = None
    ) -> CheckpointRecord:
        """Bind the claimed ranges to the staged output snapshot."""
        return self.store.record_snapshot(
            checkpoint_id=checkpoint_id,
            snapshot_id=snapshot_id,
            release_id=release_id,
        )

    def commit(self, *, checkpoint_id: str) -> CheckpointRecord:
        """Commit after the snapshot is audited and promoted."""
        return self.store.commit(checkpoint_id=checkpoint_id)

    def fail(self, *, checkpoint_id: str, reason: str) -> CheckpointRecord:
        """Mark a checkpoint failed; its offsets are retained, not committed."""
        return self.store.fail(checkpoint_id=checkpoint_id, reason=reason)

    def open_checkpoints(self) -> list[CheckpointRecord]:
        """List claimed-but-uncommitted checkpoints needing reconciliation."""
        return self.store.list_open(source_id=self.source_id)
