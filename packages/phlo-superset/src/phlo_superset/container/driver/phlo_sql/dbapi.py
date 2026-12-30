"""A Python database driver (PEP 249) that reads tables through phlo's API.

The API runs every query on the lakehouse's read-only path, where the project's rules about
hidden columns and rows apply. So there is nothing to commit, and nothing here can write.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import requests

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

apilevel = "2.0"
threadsafety = 1
# Queries come with their values written in them.
paramstyle = "qmark"

# The most rows that the API gives for one query.
MOST_ROWS = 100_000
_CONNECT_SECONDS = 10
# The API stops a query itself after two minutes, and says so.
_ANSWER_SECONDS = 150


class Error(Exception):
    """A query that phlo did not answer."""


# reason: PEP 249 asks for this name
class Warning(UserWarning):  # noqa: A001
    """Not raised; PEP 249 asks for it."""


class InterfaceError(Error):
    """The driver was used in a way that it does not support."""


class DatabaseError(Error):
    """Something went wrong on the way to the tables, or there."""


class OperationalError(DatabaseError):
    """phlo's API could not be asked."""


class ProgrammingError(DatabaseError):
    """phlo refused the query."""


class NotSupportedError(DatabaseError):
    """Something that phlo's API has no way for."""


# PEP 249 asks for these too. Nothing here is told apart that finely.
DataError = IntegrityError = InternalError = DatabaseError


# DuckDB's names for whole numbers that Superset would not take for numbers.
_WHOLE = {
    "tinyint": "smallint",
    "utinyint": "smallint",
    "usmallint": "integer",
    "uinteger": "bigint",
    "ubigint": "decimal(20,0)",
    "hugeint": "decimal(38,0)",
    "uhugeint": "decimal(38,0)",
}
# The largest whole number that Superset can put in a table of its own.
_MOST_WHOLE = 2**63 - 1


def type_name(name: str | None) -> str | None:
    """The name of a SQL type, in words that Superset knows."""
    return _WHOLE.get(name.lower(), name) if name else name


def _moment(text: str) -> datetime:
    # Python 3.10 does not read the Z of UTC.
    return datetime.fromisoformat(re.sub(r"Z$", "+00:00", text))


def _reader(kind: str | None) -> Callable[[Any], Any] | None:
    """What makes a value of this SQL type out of what JSON has for it."""
    kind = (kind or "").lower()
    if kind.startswith(("timestamp", "datetime")):
        return _moment
    if kind == "date":
        return date.fromisoformat
    if kind.startswith("time"):
        return lambda text: time.fromisoformat(re.sub(r"Z$", "+00:00", text))
    if kind.startswith(("decimal", "numeric")):
        return Decimal
    if kind.startswith(("float", "double", "real")):
        return float
    return None


def _read(value: Any, reader: Callable[[Any], Any] | None) -> Any:
    if isinstance(value, int) and abs(value) > _MOST_WHOLE:
        return Decimal(value)
    if reader is None or not isinstance(value, str):
        return value
    try:
        return reader(value)
    except (ArithmeticError, ValueError):
        # Python has no such date, for one the year 20000.
        return value


class Connection:
    """The API of one lakehouse, and the environment to read there."""

    def __init__(self, base: str, token: str, env: str) -> None:
        self.env = env
        self._base = base
        self._http = requests.Session()
        # Proxies and .netrc are for the internet, and the API is next door.
        self._http.trust_env = False
        self._http.headers["Authorization"] = f"Bearer {token}"

    def ask(self, method: str, path: str, *, body: Any = None, **query: Any) -> Any:
        """What the API answers, or an error in its words."""
        try:
            answer = self._http.request(
                method,
                f"{self._base}/api/v1/{path}",
                params={"env": self.env, **query},
                json=body,
                timeout=(_CONNECT_SECONDS, _ANSWER_SECONDS),
            )
        except requests.Timeout as exc:
            raise OperationalError("phlo's API did not answer in time.") from exc
        except requests.RequestException as exc:
            raise OperationalError(
                "phlo's API does not answer. `phlo services status` shows whether it runs."
            ) from exc
        if answer.status_code == 401:
            raise OperationalError(
                "phlo's API does not take the token of this connection. `phlo services start` "
                "gives Superset the current one."
            )
        if answer.ok:
            return answer.json()
        try:
            message = answer.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = f"phlo's API answered with status {answer.status_code}."
        kind = OperationalError if answer.status_code >= 500 else ProgrammingError
        raise kind(message)

    def cursor(self) -> Cursor:
        return Cursor(self)

    def commit(self) -> None:
        """Nothing here changes anything."""

    def rollback(self) -> None:
        """Nothing here changes anything."""

    def close(self) -> None:
        self._http.close()


class Cursor:
    """The rows of one query, which come all at once."""

    arraysize = 1

    def __init__(self, connection: Connection) -> None:
        self.connection = connection
        self.description: list[tuple[Any, ...]] | None = None
        self.rowcount = -1
        self._rows: list[tuple[Any, ...]] = []
        self._next = 0

    def execute(self, operation: str, parameters: Sequence[Any] | None = None) -> Cursor:
        if parameters:
            raise NotSupportedError("Write the values in the query itself.")
        answer = self.connection.ask(
            "POST", "queries/rows", body={"sql": operation, "row_limit": MOST_ROWS}
        )
        if answer["has_more"]:
            raise ProgrammingError(
                f"This gives more than {MOST_ROWS:,} rows. Add a LIMIT, or group them."
            )
        columns = answer["columns"]
        names = [column["name"] for column in columns]
        readers = [_reader(column["type"]) for column in columns]
        self._rows = [
            tuple(_read(row[name], reader) for name, reader in zip(names, readers, strict=True))
            for row in answer["rows"]
        ]
        self._next, self.rowcount = 0, len(self._rows)
        self.description = [
            (column["name"], type_name(column["type"]), None, None, None, None, None)
            for column in columns
        ]
        return self

    def executemany(self, operation: str, parameters: Iterable[Sequence[Any]]) -> None:
        raise NotSupportedError("phlo's API only reads.")

    def fetchone(self) -> tuple[Any, ...] | None:
        rows = self.fetchmany(1)
        return rows[0] if rows else None

    def fetchmany(self, size: int | None = None) -> list[tuple[Any, ...]]:
        start = self._next
        self._next = min(start + (self.arraysize if size is None else size), len(self._rows))
        return self._rows[start : self._next]

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self.fetchmany(len(self._rows))

    def setinputsizes(self, sizes: Any) -> None:
        """PEP 249 asks for it. There is nothing to prepare."""

    def setoutputsize(self, size: Any, column: Any = None) -> None:
        """PEP 249 asks for it. There is nothing to prepare."""

    def close(self) -> None:
        self._rows = []


def connect(
    host: str,
    port: int = 4000,
    token: str = "",
    env: str = "prod",
    scheme: str = "http",
    # Superset adds its name for DuckDB here, which the API has no use for.
    config: dict[str, Any] | None = None,
) -> Connection:
    """Get ready to ask the API at ``host``. Nothing is asked yet."""
    return Connection(f"{scheme}://{host}:{port}", token, env)
