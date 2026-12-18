"""Writers that start together on a new lake retry the moments they collide."""

from __future__ import annotations

import duckdb
import pytest

from phlo_ducklake import connection
from phlo_ducklake.connection import is_transient, retry_transient


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connection, "_backoff_sleep", lambda _: None)


@pytest.mark.parametrize(
    "message",
    [
        "Failed to initialize DuckLake: Failed to execute query: database is locked",
        "TransactionContext Error: Failed to commit: Failed to commit DuckLake transaction.",
    ],
)
def test_concurrent_writer_errors_are_transient(message: str) -> None:
    assert is_transient(duckdb.TransactionException(message))
    assert not is_transient(duckdb.CatalogException("Table raw.x does not exist"))
    assert not is_transient(ValueError("database is locked"))


def test_a_transient_failure_is_retried() -> None:
    calls = []

    def operation() -> str:
        calls.append(1)
        if len(calls) < 3:
            raise duckdb.IOException("database is locked")
        return "done"

    assert retry_transient(operation) == "done"
    assert len(calls) == 3


def test_other_failures_and_exhausted_retries_are_raised() -> None:
    def broken() -> None:
        raise duckdb.CatalogException("no such table")

    with pytest.raises(duckdb.CatalogException):
        retry_transient(broken)

    def locked() -> None:
        raise duckdb.IOException("database is locked")

    with pytest.raises(duckdb.IOException):
        retry_transient(locked, attempts=2)
