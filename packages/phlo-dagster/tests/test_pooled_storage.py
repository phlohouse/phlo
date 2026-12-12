"""Dagster's Postgres storage, reusing one connection per process."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from dagster._core.instance.config import dagster_instance_config_schema
from dagster._config import validate_config
from sqlalchemy import exc, pool

from phlo_dagster import pooled_storage

TEMPLATE = Path(pooled_storage.__file__).with_name("templates") / "dagster.yaml"
URL = "postgresql://phlo:secret@postgres:5432/phlo"


def test_the_engine_keeps_one_idle_connection_per_process() -> None:
    engine = pooled_storage.pooled_engine(URL)

    assert isinstance(engine.pool, pool.QueuePool)
    assert engine.pool.size() == pooled_storage.POOL_SIZE == 1
    assert engine.pool._max_overflow == pooled_storage.MAX_OVERFLOW
    assert engine.pool._recycle == pooled_storage.POOL_RECYCLE_SECONDS
    assert engine.dialect.driver == "psycopg2"
    engine.dispose()


def test_a_connection_from_another_process_is_never_reused() -> None:
    record = SimpleNamespace(info={}, dbapi_connection=object())
    proxy = SimpleNamespace(dbapi_connection=record.dbapi_connection)
    pooled_storage.remember_pid(None, record)

    pooled_storage.refuse_other_pid(None, record, proxy)  # same process: kept

    record.info["pid"] = os.getpid() + 1  # as if opened before a fork
    with pytest.raises(exc.DisconnectionError):
        pooled_storage.refuse_other_pid(None, record, proxy)
    assert record.dbapi_connection is None
    assert proxy.dbapi_connection is None


def test_the_generated_instance_uses_the_pooled_storage_with_the_stock_config() -> None:
    config = yaml.safe_load(TEMPLATE.read_text())
    storage = config["storage"]["custom"]

    assert (storage["module"], storage["class"]) == (
        "phlo_dagster.pooled_storage",
        "PooledPostgresStorage",
    )
    assert validate_config(dagster_instance_config_schema(), config).success
    assert validate_config(
        pooled_storage.PooledPostgresStorage.config_type(), storage["config"]
    ).success


def test_the_storage_is_built_like_the_stock_one(monkeypatch) -> None:
    built = {}

    def init(
        self, postgres_url, should_autocreate_tables=True, inst_data=None, token_provider=None
    ):
        built.update(url=postgres_url, autocreate=should_autocreate_tables, inst=inst_data)

    monkeypatch.setattr(pooled_storage.PooledPostgresStorage, "__init__", init)
    pooled_storage.PooledPostgresStorage.from_config_value(
        None,
        {
            "postgres_db": {
                "hostname": "postgres",
                "port": 5432,
                "username": "phlo",
                "password": "secret",
                "db_name": "phlo",
            }
        },
    )
    assert built["url"].startswith("postgresql://phlo:secret@postgres:5432/phlo")
    assert built["autocreate"] is True


def test_a_found_table_is_asked_about_once() -> None:
    asked: list[str] = []

    def has_table(name: str) -> bool:
        asked.append(name)
        return name == "asset_event_tags"

    remembered = pooled_storage.FoundTables(has_table)

    assert remembered("asset_event_tags")
    assert remembered("asset_event_tags")
    assert asked == ["asset_event_tags"]


def test_a_missing_table_is_asked_about_again() -> None:
    created: set[str] = set()
    asked: list[str] = []

    def has_table(name: str) -> bool:
        asked.append(name)
        return name in created

    remembered = pooled_storage.FoundTables(has_table)

    assert not remembered("asset_event_tags")
    created.add("asset_event_tags")
    assert remembered("asset_event_tags")
    assert asked == ["asset_event_tags", "asset_event_tags"]


def test_an_upgrade_forgets_the_found_tables() -> None:
    tables = {"asset_event_tags"}
    asked: list[str] = []

    def has_table(name: str) -> bool:
        asked.append(name)
        return name in tables

    found = pooled_storage.FoundTables(has_table)
    assert found("asset_event_tags")

    def upgrade() -> None:
        tables.clear()

    pooled_storage.forgetting_on_upgrade(upgrade, found)()

    assert not found("asset_event_tags")
    assert asked == ["asset_event_tags", "asset_event_tags"]
