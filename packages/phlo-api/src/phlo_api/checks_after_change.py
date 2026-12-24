"""The checks of a table, run again after a person changes it with SQL.

A model or load checks its table when it runs. A change by hand is no such run,
so the checks that the asset describes as SQL (:mod:`phlo.table_checks`) run
here instead, on the engine's read-only path. They only say how the table is
now: the change is made, and its author can go back.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from phlo.capabilities.read_only_query import ReadOnlyQueryBudget, ReadOnlyQueryEngine
from phlo.logging import get_logger
from phlo.security.access_policy import policy_for_table
from phlo.security.policies_now import policies_for_reader
from phlo.sql_changes import tables_read
from phlo.table_checks import TableCheck

from phlo_api.v1_contract import WireModel

logger = get_logger(__name__)
# Someone waits for the answer, so only so many checks for only so long.
MOST_CHECKS = 20
CHECKS_SECONDS = 30.0


class CheckView(WireModel):
    """How one of the table's checks went after the change."""

    name: str
    # What holds when the check passes.
    about: str
    # ``None`` when it did not run; ``reason`` then says why.
    passed: bool | None
    # How many rows break it.
    rows: int | None = None
    reason: str | None = None


@dataclass(frozen=True)
class TableChecks:
    """The checks of a table, and where and for whom they run."""

    checks: Sequence[TableCheck]
    engine: ReadOnlyQueryEngine
    scope: str
    may_query: Callable[[str], bool]

    async def run(
        self, seconds: float, should_cancel: Callable[[], bool] | None = None
    ) -> list[CheckView]:
        """Run every check, one at a time. This never raises: the change is made."""
        until = time.monotonic() + min(seconds, CHECKS_SECONDS)
        views = []
        for at, check in enumerate(self.checks):
            left = until - time.monotonic()
            if at >= MOST_CHECKS or left <= 0 or (should_cancel is not None and should_cancel()):
                views.append(_not_run(check, "There was no time left for it."))
                continue
            views.append(await self._one(check, left, should_cancel))
        return views

    async def _one(
        self, check: TableCheck, seconds: float, should_cancel: Callable[[], bool] | None
    ) -> CheckView:
        try:
            sql = self.engine.validate(
                f"SELECT count(*) AS broken_rows FROM ({check.failing_rows.strip().rstrip(';')}\n)"
                " AS broken",
                self.scope,
            )
            tables = tables_read(sql, dialect=self.engine.sql_dialect, catalog=self.scope)
            if not all(self.may_query(table) for table in tables):
                return _not_run(check, "It reads a table that you may not query.")
            if _something_hidden(tables):
                return _not_run(
                    check, "It reads a table with columns or rows that are hidden from you."
                )
            answer = await asyncio.wait_for(
                self.engine.run(
                    sql,
                    scope=self.scope,
                    limit=1,
                    budget=ReadOnlyQueryBudget(rows=1, seconds=seconds, admission_wait=2),
                    should_cancel=should_cancel,
                ),
                timeout=seconds,
            )
            rows = int(next(iter(answer["rows"][0].values())))
        except Exception:  # reason: the change is made, so a check that cannot run only says so
            logger.info("check_after_change_not_run", check=check.name, exc_info=True)
            return _not_run(check, "The query engine could not run it.")
        return CheckView(name=check.name, about=check.about, passed=rows == 0, rows=rows)


def _not_run(check: TableCheck, reason: str) -> CheckView:
    return CheckView(name=check.name, about=check.about, passed=None, reason=reason)


def _something_hidden(tables: set[str]) -> bool:
    """Whether a check would count what is shown in place of the data."""
    policies = policies_for_reader()
    return any(policy_for_table(policies, *table.split(".", 1)) is not None for table in tables)


def checks_said(checks: Sequence[CheckView]) -> tuple[str | None, str | None]:
    """How the checks went, as a line for good news and one for bad."""
    passed = [check for check in checks if check.passed]
    failed = [check for check in checks if check.passed is False]
    skipped = [check for check in checks if check.passed is None]
    good = f"{_counted(len(passed), 'check')} passed." if passed else None
    bad = []
    if failed:
        listed = ", ".join(
            f"{check.about} ({_counted(check.rows or 0, 'row')})" for check in failed
        )
        bad.append(f"{len(failed)} of {_counted(len(checks), 'check')} failed: {listed}.")
    if skipped:
        bad.append(f"{_counted(len(skipped), 'check')} did not run. {skipped[0].reason}")
    return good, " ".join(bad) or None


def _counted(count: int, noun: str) -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


__all__ = ["CheckView", "TableChecks", "checks_said"]
