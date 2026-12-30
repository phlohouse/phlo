"""The ``ai_*`` functions in a SQL model, for the packages that run models.

Whoever runs the models gives phlo a model's SQL as it would run now, after the
models that it reads are built, and runs what comes back in its place. That has
the answers in it, so the engine that builds the model needs no model provider,
no key and no function of phlo's.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Coroutine, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import sqlglot
from sqlglot import exp

from phlo.ai_functions.calls import mentions_a_function
from phlo.ai_functions.statements import (
    Asker,
    OnProgress,
    WithAnswers,
    with_answers,
    without_asking,
)
from phlo.capabilities.interfaces import RefQueryCatalogManager, TabularQueryEngine
from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, ReadOnlyQueryRejected
from phlo.capabilities.refs import is_owned_ref
from phlo.capabilities.resolver import resolve_capability
from phlo.config.project import get_default_environment_ref
from phlo.exceptions import PhloConfigError
from phlo.logging_context import get_logger

if TYPE_CHECKING:
    from pathlib import Path

    from phlo.capabilities.runtime import RuntimeContext

logger = get_logger(__name__)

# Who is on the record for what a run asks.
_PERSON = "phlo"
_Refused = ReadOnlyQueryInvalid | ReadOnlyQueryRejected


# Runs a query in a dialect, and gives its columns and rows.
type Read = Callable[[str, str], tuple[Sequence[str], Sequence[Sequence[object]]]]


class ModelTexts:
    """Reads the texts of models where a run works, and asks about them.

    ``read`` runs a query, in the dialect that it is given, where the models are built.
    """

    def __init__(
        self,
        root: Path,
        read: Read,
        *,
        ask: bool = True,
        say: OnProgress | None = None,
    ) -> None:
        self._root = root
        self._run = read
        self.asks = ask
        # Hears how far it is, and what is wrong with the answers, instead of the log.
        self.say: OnProgress = say or logger.info

    def answered(
        self, name: str, compiled: str, written: str | None = None, *, dialect: str
    ) -> str:
        """The SQL of the model ``name`` with the answers in it.

        ``compiled`` is what the engine would run, with the real names of the tables.
        ``written`` is the same query with the model's own names, when the result has to
        keep those. Raises ``PhloConfigError`` for a model that cannot have its answers.
        """
        seen: list[Mapping[str, object] | _Refused] = []

        async def fetch(sql: str, limit: int) -> Mapping[str, object]:
            # Not in another thread: some connections are tied to the one that opened them.
            try:
                found = self._read(sql, limit, dialect)
            except (ReadOnlyQueryInvalid, ReadOnlyQueryRejected) as exc:
                seen.append(exc)
                raise
            seen.append(found)
            return found

        async def work() -> WithAnswers:
            if not self.asks:
                return await without_asking(compiled, dialect=dialect, fetch=fetch, root=self._root)
            return await with_answers(
                compiled,
                dialect=dialect,
                fetch=fetch,
                root=self._root,
                asker=Asker(_PERSON, get_default_environment_ref(self._root)[0]),
                on_progress=lambda words: self.say(f"{name}: {words}"),
            )

        try:
            done = _wait_for(work())
            sql = done.sql
            if written is not None:
                sql = _wait_for(self._again(written, seen, dialect))
        except (ReadOnlyQueryInvalid, ReadOnlyQueryRejected) as exc:
            raise PhloConfigError(
                message=f"{name} was not built, because it needs answers from the model: {exc}",
                suggestions=[
                    "The answers that phlo has are kept, so another run goes on from there"
                ],
            ) from exc
        if done.warning:
            self.say(f"{name}: {done.warning}")
        return sql

    async def _again(
        self, written: str, seen: list[Mapping[str, object] | _Refused], dialect: str
    ) -> str:
        """Put the same answers into the same query under its other names."""
        rows = iter(seen)
        another = ReadOnlyQueryInvalid(
            "It reads a model that has ai_ functions too and is not saved. Save that one as a table."
        )

        async def fetch(_sql: str, _limit: int) -> Mapping[str, object]:
            if (found := next(rows, None)) is None:
                raise another
            if isinstance(found, (ReadOnlyQueryInvalid, ReadOnlyQueryRejected)):
                raise found
            return found

        done = await without_asking(written, dialect=dialect, fetch=fetch, root=self._root)
        if next(rows, None) is not None:
            raise another
        return done.sql

    def _read(self, sql: str, limit: int, dialect: str) -> Mapping[str, object]:
        query = sqlglot.parse_one(sql, read=dialect)
        assert isinstance(query, exp.Query)
        limited = exp.select("*").from_(query.subquery("phlo_texts")).limit(limit + 1)
        try:
            columns, found = self._run(limited.sql(dialect=dialect), dialect)
        # reason: every engine's driver has errors of its own
        except Exception as exc:  # noqa: BLE001
            raise ReadOnlyQueryRejected(f"phlo could not read its texts. {exc}") from exc
        rows = [dict(zip(columns, row, strict=True)) for row in found]
        return {"columns": list(columns), "rows": rows[:limit], "has_more": len(rows) > limit}


def engine_reader(runtime: RuntimeContext | None = None, ref: str | None = None) -> Read:
    """Read with the project's query engine, on the private copy or environment of ``ref``."""
    found = resolve_capability("query_engine", runtime=runtime)
    if found is None or not isinstance(found.provider, TabularQueryEngine):
        raise PhloConfigError(
            message="The ai_ functions need a query engine that can read the texts, and "
            + ("none is selected" if found is None else f"{found.name!r} cannot"),
            suggestions=["Set capabilities.defaults.query_engine in phlo.yaml"],
        )
    engine: Any = found.provider
    catalog: str | None = None
    if ref and is_owned_ref(ref):
        if not isinstance(engine, RefQueryCatalogManager):
            raise PhloConfigError(
                message=f"The {found.name!r} query engine cannot read the private copy {ref!r}, "
                "which the ai_ functions need",
                suggestions=["Nothing was built, and the live tables were not touched"],
            )
        catalog = engine.provision_ref_query_catalog(ref)
    elif ref and hasattr(engine, "for_ref"):
        # An environment has a ref of its own, on engines that know refs.
        engine = engine.for_ref(ref)

    def read(sql: str, dialect: str) -> tuple[Sequence[str], Sequence[Sequence[object]]]:
        if catalog is not None:
            query = sqlglot.parse_one(sql, read=dialect)
            # On a private copy, a name without a catalog would be the live table.
            for table in query.find_all(exp.Table):
                if table.db and not table.catalog:
                    table.set("catalog", exp.to_identifier(catalog, quoted=True))
            sql = query.sql(dialect=dialect)
        rows = engine.query(sql)
        return rows.columns, rows.rows

    return read


def _wait_for[T](work: Coroutine[Any, Any, T]) -> T:
    """Run ``work`` to its end, also where this thread has an event loop already."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(work)
    done: list[T] = []
    failed: list[BaseException] = []

    def run() -> None:
        try:
            done.append(asyncio.run(work))
        # reason: raised again below, in the thread that waits
        except BaseException as exc:  # noqa: BLE001
            failed.append(exc)

    thread = threading.Thread(target=run, name="phlo-ai-functions")
    thread.start()
    thread.join()
    if failed:
        raise failed[0]
    return done[0]


__all__ = ["ModelTexts", "Read", "engine_reader", "mentions_a_function"]
