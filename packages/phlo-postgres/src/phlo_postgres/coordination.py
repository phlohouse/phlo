"""PostgreSQL providers for the ``coordination_lock`` and ``operation_control_store`` capabilities."""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from phlo.capabilities import CoordinationLockSpec, OperationControlStoreSpec

from phlo_postgres.operation_controls import PostgresOperationControls

if TYPE_CHECKING:
    from collections.abc import Generator


class PostgresCoordinationLock:
    """Serialise holders of one key with a PostgreSQL transaction advisory lock.

    The lock lasts for the ``with`` block; PostgreSQL releases it when the
    connection closes, including after a process failure.
    """

    @contextmanager
    def lock(self, key: str) -> Generator[None, None, None]:
        """Hold the named lock for the duration of the block."""
        from phlo_postgres.resource import PostgresResource

        with PostgresResource() as database, database.transactional_cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (key,))
            yield


class PostgresOperationControlStoreProvider:
    """Open the shared PostgreSQL operation-controls store."""

    def open(self, db_url: str, namespace: str) -> PostgresOperationControls:
        """Return the store for ``db_url`` and ``namespace``."""
        return PostgresOperationControls(db_url, namespace)


def get_coordination_locks() -> list[CoordinationLockSpec]:
    """Return the PostgreSQL coordination lock capability spec."""
    return [CoordinationLockSpec(name="postgres", provider=PostgresCoordinationLock())]


def get_operation_control_stores() -> list[OperationControlStoreSpec]:
    """Return the PostgreSQL operation-controls store capability spec."""
    return [
        OperationControlStoreSpec(name="postgres", provider=PostgresOperationControlStoreProvider())
    ]
