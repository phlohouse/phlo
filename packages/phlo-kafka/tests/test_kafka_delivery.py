"""A load that dies or fails part way neither loses nor doubles rows.

The consumer asset runs as it does in a project: the real Kafka resource, the
project's checkpoint file and a real Iceberg table. Only the broker is a fake.
"""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest
from phlo.capabilities.registry import CapabilityRegistry
from phlo.logging import get_logger
from phlo_iceberg.resource import IcebergResource
from pyiceberg.catalog.sql import SqlCatalog

from phlo_kafka import checkpoints
from phlo_kafka.assets import clear_kafka_assets, phlo_kafka_consumer
from phlo_kafka.local_checkpoints import LocalIngestionCheckpointStore


class Died(BaseException):
    """The process is gone: no handler of the consumer gets to run."""


class Broker:
    """One partition of one topic, with the offset each group has committed."""

    def __init__(self) -> None:
        self.log: list[bytes] = []
        self.committed = 0

    def send(self, *rows: tuple[str, int]) -> None:
        self.log += [json.dumps({"id": key, "value": value}).encode() for key, value in rows]

    def module(self) -> SimpleNamespace:
        broker = self

        class Message:
            def __init__(self, offset: int) -> None:
                self._offset = offset

            def topic(self) -> str:
                return "orders"

            def partition(self) -> int:
                return 0

            def offset(self) -> int:
                return self._offset

            def value(self) -> bytes:
                return broker.log[self._offset]

            def error(self) -> None:
                return None

        class Consumer:
            def __init__(self, config: dict) -> None:
                self._position = broker.committed

            def subscribe(self, topics: list[str]) -> None: ...

            def list_topics(self, timeout: float | None = None) -> None: ...

            def close(self) -> None: ...

            def poll(self, timeout: float | None = None) -> Message | None:
                if self._position >= len(broker.log):
                    return None
                self._position += 1
                return Message(self._position - 1)

            def commit(self, *, offsets: list, asynchronous: bool) -> None:
                (broker.committed,) = [item.offset for item in offsets]

        return SimpleNamespace(
            Consumer=Consumer,
            TopicPartition=lambda topic, partition, offset: SimpleNamespace(offset=offset),
        )


@pytest.fixture
def lake(tmp_path, monkeypatch):
    """Return the broker, a way to run the consumer once, and a way to read the table."""
    broker = Broker()
    monkeypatch.setitem(sys.modules, "confluent_kafka", broker.module())
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(checkpoints, "get_capability_registry", lambda: CapabilityRegistry())
    catalog = SqlCatalog(
        "test", uri=f"sqlite:///{tmp_path / 'catalog.db'}", warehouse=tmp_path.as_uri()
    )
    catalog.create_namespace("raw")
    for module in ("tables", "resource", "catalog"):
        monkeypatch.setattr(f"phlo_iceberg.{module}.get_catalog", lambda ref: catalog)
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(strategy="branch")
    )
    store = IcebergResource(ref="main")
    monkeypatch.setattr(
        "phlo_kafka.assets.resolve_capability", lambda _: SimpleNamespace(provider=store)
    )
    clear_kafka_assets()
    spec = phlo_kafka_consumer(
        name="orders",
        topic_pattern="orders",
        destination_table="raw.orders",
        unique_key="id",
        group="ingestion",
        max_records_per_batch=3,
    )

    def run() -> str:
        [result] = spec.run.fn(SimpleNamespace(logger=get_logger(__name__)))
        return result.metadata["status"]

    def rows() -> list[tuple[str, int]]:
        if not catalog.table_exists("raw.orders"):
            return []
        table = catalog.load_table("raw.orders").scan().to_arrow()
        return sorted((row["id"], row["value"]) for row in table.to_pylist())

    yield SimpleNamespace(broker=broker, run=run, rows=rows, store=store)
    clear_kafka_assets()


def _fail_once(monkeypatch, owner, name: str, error: BaseException, *, after: bool) -> None:
    original = getattr(owner, name)
    pending = [error]

    def failing(*args, **kwargs):
        if pending and not after:
            raise pending.pop()
        result = original(*args, **kwargs)
        if pending:
            raise pending.pop()
        return result

    monkeypatch.setattr(owner, name, failing)


@pytest.mark.parametrize("more_arrive", [False, True])
@pytest.mark.parametrize(
    ("step", "after", "error"),
    [
        ("merge_parquet", False, RuntimeError("disk full")),
        ("merge_parquet", False, Died()),
        ("merge_parquet", True, Died()),
        ("commit", False, Died()),
        ("offsets", False, Died()),
    ],
    ids=["write refused", "before the write", "after the write", "before checkpoint", "before ack"],
)
def test_a_run_that_stops_part_way_is_finished_by_the_next(
    lake, monkeypatch, step, after, error, more_arrive
):
    lake.broker.send(("a", 1), ("b", 2), ("a", 3))
    owner, name = {
        "merge_parquet": (lake.store, "merge_parquet"),
        "commit": (LocalIngestionCheckpointStore, "commit"),
        "offsets": (sys.modules["confluent_kafka"].Consumer, "commit"),
    }[step]
    if owner is lake.store:
        owner = type(lake.store)
    _fail_once(monkeypatch, owner, name, error, after=after)

    with pytest.raises(type(error)):
        lake.run()
    assert lake.broker.committed == 0, "offsets moved on before the load was finished"
    if more_arrive:
        lake.broker.send(("b", 20), ("c", 4))

    for _ in range(3):
        if lake.broker.committed < len(lake.broker.log):
            lake.run()

    assert lake.broker.committed == len(lake.broker.log)
    expected = [("a", 3), ("b", 20), ("c", 4)] if more_arrive else [("a", 3), ("b", 2)]
    assert lake.rows() == expected
