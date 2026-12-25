"""Bringing back a table that was dropped, for SQL and for the page that lists them."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from phlo.capabilities.interfaces import TableNameTaken
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.storage.dropped import dropped_table_store, undrop

from phlo_api.errors import (
    BackendUnavailableError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnsupportedCapabilityError,
)

logger = get_logger(__name__)


async def bring_back(
    table: str,
    *,
    ref: str,
    by: str,
    seconds: float,
    as_name: str | None = None,
    drop_id: str | None = None,
) -> str:
    """Bring ``table`` back and return its name, or raise the ``PhloApiError`` that says why not."""
    work = asyncio.create_task(
        asyncio.to_thread(undrop, table, as_name=as_name, drop_id=drop_id, by=by, ref=ref)
    )
    try:
        # A thread cannot be stopped halfway. The table is there once the store is done.
        return await asyncio.wait_for(asyncio.shield(work), timeout=seconds)
    except TimeoutError as exc:
        # Nobody waits for it now, and what goes wrong still has to be seen.
        work.add_done_callback(_note_failure)
        raise BackendUnavailableError(
            f"{table} is not back after {seconds:.0f} seconds. Phlo goes on with it, so look "
            "for the table in a while.",
            code="undrop_still_running",
        ) from exc
    except TableNameTaken as exc:
        raise ConflictError(
            f"{exc} Rename that one first, or open Tables, then Dropped, to bring this one "
            "back under another name.",
            code="table_name_taken",
        ) from exc
    except LookupError as exc:
        raise NotFoundError(str(exc), code="dropped_table_gone") from exc
    except PermissionError as exc:
        raise ForbiddenError(str(exc), code="main_is_protected") from exc
    except PhloConfigError as exc:
        raise UnsupportedCapabilityError(exc.message, code="undrop_unsupported") from exc


def _note_failure(work: asyncio.Task[str]) -> None:
    if not work.cancelled() and (problem := work.exception()):
        logger.error("undrop_failed", error=str(problem))


async def drop_just_made(table: str, ref: str) -> str | None:
    """The id of the drop that somebody just made, where the table can be brought back."""

    def read() -> str | None:
        since = datetime.now(UTC) - timedelta(hours=1)
        found = dropped_table_store().dropped_tables(
            since=since, table_name=table, override_ref=ref
        )
        return next((dropped.drop_id for dropped in found), None)

    try:
        return await asyncio.wait_for(asyncio.to_thread(read), timeout=5)
    except PhloConfigError:
        return None
    except Exception:  # reason: the drop is made, and only the way back depends on this
        logger.info("drop_not_read", table=table, exc_info=True)
        return None


__all__ = ["bring_back", "drop_just_made"]
