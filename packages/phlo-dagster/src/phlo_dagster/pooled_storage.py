"""Postgres storage for Dagster that reuses its database connection.

``dagster-postgres`` opens and closes a new database connection for every
read and write outside the webserver (it uses SQLAlchemy's ``NullPool``). A
run writes an event for every step, output, materialization and check, so a
run worker spends much of its time connecting: a 50-model dbt group stored
about 160 events and spent two thirds of that time opening connections.

:class:`PooledPostgresStorage` is the same storage with the event log
holding one idle connection per process (more are opened while threads need
them and closed again); run and schedule storage still connect per query.
The configuration is the stock ``postgres`` storage config, so it is a
drop-in ``storage: custom:`` entry in ``dagster.yaml``.

A pooled connection must never cross a fork: an engine first used in a parent
process forgets its pooled connections in a child, which opens its own.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from dagster._core.storage.config import PostgresStorageConfig, pg_config
from dagster._serdes import ConfigurableClassData
from dagster_postgres.storage import DagsterPostgresStorage
from dagster_postgres.utils import (
    create_pg_engine,
    get_token_provider_from_config,
    pg_url_from_config,
)
from sqlalchemy import event, exc

#: Idle connections kept per engine and process.
POOL_SIZE = 1
#: Extra connections allowed while threads need them; closed when returned.
MAX_OVERFLOW = 10
#: Replace a pooled connection after this many seconds (server-side timeouts).
POOL_RECYCLE_SECONDS = 1800


def remember_pid(_dbapi_connection: Any, connection_record: Any) -> None:
    """Record which process opened a pooled connection."""
    connection_record.info["pid"] = os.getpid()


def refuse_other_pid(_dbapi_connection: Any, connection_record: Any, proxy: Any) -> None:
    """Refuse a pooled connection opened by another process; the pool opens a new one.

    This is SQLAlchemy's documented recipe for pools used with multiprocessing.
    """
    pid = os.getpid()
    if connection_record.info.get("pid") != pid:
        connection_record.dbapi_connection = proxy.dbapi_connection = None
        raise exc.DisconnectionError(
            f"Connection record belongs to pid {connection_record.info.get('pid')}, "
            f"attempting to check out in pid {pid}"
        )


def pooled_engine(postgres_url: str, token_provider: Any = None) -> Any:
    """Return an autocommit engine that keeps one connection per process."""
    engine = create_pg_engine(
        postgres_url,
        token_provider,
        isolation_level="AUTOCOMMIT",
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_recycle=POOL_RECYCLE_SECONDS,
        pool_pre_ping=True,
    )
    event.listen(engine, "connect", remember_pid)
    event.listen(engine, "checkout", refuse_other_pid)
    return engine


def remembering_found_tables(has_table: Callable[[str], bool]) -> Callable[[str], bool]:
    """``has_table`` that asks the database once per table it finds.

    Dagster checks that the asset event tags table exists before storing every
    materialization's tags. The check runs while ``store_event`` holds the
    pooled connection, so each one opened and closed a second connection: 50
    dbt models spent about 0.6 s on it. Tables are only ever added, so a table
    found once is remembered; a missing table is asked about again.
    """
    found: set[str] = set()

    def remembered(table_name: str) -> bool:
        if table_name in found:
            return True
        exists = has_table(table_name)
        if exists:
            found.add(table_name)
        return exists

    return remembered


class PooledPostgresStorage(DagsterPostgresStorage):
    """``DagsterPostgresStorage`` whose event log reuses one connection per process."""

    def __init__(
        self,
        postgres_url: str,
        should_autocreate_tables: bool = True,
        inst_data: ConfigurableClassData | None = None,
        token_provider: Any = None,
    ) -> None:
        super().__init__(
            postgres_url,
            should_autocreate_tables=should_autocreate_tables,
            inst_data=inst_data,
            token_provider=token_provider,
        )
        # Only the event log is pooled: runs write nearly all their rows there.
        # Run and schedule storage keep connecting per query, so a process
        # holds at most one idle connection and many concurrent run and step
        # processes stay well inside Postgres's connection limit. The
        # webserver swaps in its own pooled engines via optimize_for_webserver.
        # dagster-postgres takes no engine options, so replace the engine it built.
        events = self._event_log_storage
        events._engine.dispose()
        events._engine = pooled_engine(postgres_url, token_provider)
        # reason: dagster-postgres builds the event log itself; wrap its bound method in place.
        setattr(events, "has_table", remembering_found_tables(events.has_table))  # noqa: B010

    @classmethod
    def config_type(cls) -> Any:
        """Accept the stock ``postgres`` storage configuration."""
        return pg_config()

    @classmethod
    def from_config_value(
        cls, inst_data: ConfigurableClassData | None, config_value: PostgresStorageConfig
    ) -> PooledPostgresStorage:
        """Build the storage from ``dagster.yaml``, exactly like the stock one."""
        return cls(
            inst_data=inst_data,
            postgres_url=pg_url_from_config(config_value),
            should_autocreate_tables=config_value.get("should_autocreate_tables", True),
            token_provider=get_token_provider_from_config(config_value),
        )
