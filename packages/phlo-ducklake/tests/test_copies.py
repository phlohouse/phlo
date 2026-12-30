"""Private copies of the lakehouse: isolated, complete, and never broken by clean-up."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from phlo.capabilities.interfaces import LakeCopyStore
from phlo.capabilities.lake_copies import LAKE_COPY_DAYS
from phlo.capabilities.refs import new_try_ref
from phlo.exceptions import PhloConfigError

from phlo_ducklake import copies
from phlo_ducklake.connection import attach_options_sql, lake_connection, quote_literal

if TYPE_CHECKING:
    from phlo_ducklake.resource import DuckLakeResource

ROWS = 5000


@pytest.fixture
def ref() -> str:
    return new_try_ref("orders", datetime.now(UTC))


@pytest.fixture
def lake(store: DuckLakeResource) -> DuckLakeResource:
    with store.connect() as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS lake.raw")
        conn.execute(
            f"CREATE TABLE lake.raw.orders AS SELECT i AS id, 'n' || i AS s FROM range({ROWS}) t(i)"
        )
        conn.execute("CREATE VIEW lake.raw.order_ids AS SELECT id FROM lake.raw.orders")
    return store


def _count(store: DuckLakeResource, ref: str | None = None, table: str = "orders") -> int:
    settings = copies.copy_settings(store.settings, ref) if ref else store.settings
    with lake_connection(settings, read_only=True) as conn:
        return conn.execute(f"SELECT count(*) FROM lake.raw.{table}").fetchone()[0]


def _files(store: DuckLakeResource) -> set[Path]:
    return set(Path(store.settings.data_path()).rglob("*.parquet"))


def _run(store: DuckLakeResource, ref: str, *statements: str) -> None:
    with lake_connection(copies.copy_settings(store.settings, ref)) as conn:
        for statement in statements:
            conn.execute(statement)


def _expire_everything(store: DuckLakeResource) -> list[str]:
    return store._expire(-1, dry_run=False)["files"]


def test_the_store_declares_the_capability(store: DuckLakeResource) -> None:
    assert isinstance(store, LakeCopyStore)


def test_neither_side_sees_the_others_writes(lake: DuckLakeResource, ref: str) -> None:
    before = _files(lake)
    lake.create_lake_copy(ref, source="main")
    assert _files(lake) == before, "a copy must not copy data"

    _run(lake, ref, "DELETE FROM lake.raw.orders WHERE id < 100")
    with lake.connect() as conn:
        conn.execute("INSERT INTO lake.raw.orders VALUES (-1, 'live')")

    assert _count(lake) == ROWS + 1
    assert _count(lake, ref) == ROWS - 100
    assert _count(lake, ref, "order_ids") == ROWS - 100, "a copied view reads the copy"
    assert lake.list_lake_copies() == [ref]


def test_a_copied_view_reads_the_copy_with_the_live_lake_attached_too(
    lake: DuckLakeResource, ref: str
) -> None:
    """DuckDB stores a view without its catalogue name, however the view was written."""
    with lake.connect() as conn:
        conn.execute("CREATE VIEW lake.raw.named AS SELECT * FROM lake.raw.orders")
    lake.create_lake_copy(ref, source="main")
    _run(
        lake,
        ref,
        "DELETE FROM lake.raw.orders WHERE id < 100",
        "CREATE VIEW lake.raw.made_by_the_try AS SELECT * FROM lake.raw.orders",
    )

    with lake_connection(lake.settings, read_only=True) as conn:
        copy = lake.engine_attachment("duckdb", ref=ref)
        assert copy is not None
        options = attach_options_sql(copy.options)
        conn.execute(f"ATTACH {quote_literal(copy.path)} AS other{options}")
        for view in ("named", "order_ids", "made_by_the_try"):
            count = conn.execute(f"SELECT count(*) FROM other.raw.{view}").fetchone()
            assert count == (ROWS - 100,), view
        assert conn.execute("SELECT count(*) FROM lake.raw.named").fetchone() == (ROWS,)


def test_a_copy_of_a_copy_is_the_same_moment(lake: DuckLakeResource, ref: str) -> None:
    base = new_try_ref("orders-base", datetime.now(UTC))
    lake.create_lake_copy(base, source="main")
    with lake.connect() as conn:
        conn.execute("DELETE FROM lake.raw.orders")
    lake.create_lake_copy(ref, source=base)
    assert _count(lake, ref) == ROWS


def test_clean_up_of_the_live_lake_keeps_what_a_copy_reads(
    lake: DuckLakeResource, ref: str
) -> None:
    lake.create_lake_copy(ref, source="main")
    with lake.connect() as conn:
        conn.execute("CREATE OR REPLACE TABLE lake.raw.orders AS SELECT 1 AS id, 'x' AS s")

    assert _expire_everything(lake) == []
    assert _count(lake, ref) == ROWS

    lake.drop_lake_copy(ref)
    assert _count(lake) == 1
    assert len(_files(lake)) <= 1, "the kept files go once the copy does"


def test_dropping_a_copy_deletes_only_what_it_wrote(lake: DuckLakeResource, ref: str) -> None:
    before = _files(lake)
    lake.create_lake_copy(ref, source="main")
    _run(
        lake,
        ref,
        f"CREATE OR REPLACE TABLE lake.raw.orders AS SELECT i AS id, 'z' AS s FROM range({ROWS}) t(i)",
        f"CREATE TABLE lake.raw.extra AS SELECT i FROM range({ROWS}) t(i)",
        "DELETE FROM lake.raw.extra WHERE i < 2000",
        "DROP TABLE lake.raw.extra",
    )
    assert len(_files(lake)) > len(before)

    lake.drop_lake_copy(ref)

    assert _files(lake) == before
    assert lake.list_lake_copies() == []
    assert _count(lake) == ROWS
    lake.drop_lake_copy(ref)  # already gone


def test_an_expired_copy_does_not_hold_files_for_ever(lake: DuckLakeResource) -> None:
    old = new_try_ref("orders", datetime.now(UTC) - timedelta(days=LAKE_COPY_DAYS, minutes=1))
    lake.create_lake_copy(old, source="main")
    with lake.connect() as conn:
        conn.execute("CREATE OR REPLACE TABLE lake.raw.orders AS SELECT 1 AS id, 'x' AS s")

    assert _expire_everything(lake)
    assert lake.list_lake_copies() == []


def test_a_copy_still_being_made_holds_files_too(lake: DuckLakeResource, ref: str) -> None:
    target = Path(copies.copy_settings(lake.settings, ref).catalog()[1])
    target.parent.mkdir(parents=True)
    target.with_name(target.name + ".partial").touch()
    assert copies.release_files(lake.settings) is False
    lake.drop_lake_copy(ref)
    assert copies.release_files(lake.settings) is True


def test_the_engine_attaches_the_copy_and_never_the_live_lake_instead(
    lake: DuckLakeResource, ref: str
) -> None:
    with pytest.raises(PhloConfigError, match="no copy"):
        lake.engine_attachment("duckdb", ref=ref)
    lake.create_lake_copy(ref, source="main")
    attachment = lake.engine_attachment("duckdb", ref=ref)
    assert attachment is not None
    assert ref in attachment.path
    assert attachment.options["data_path"] == lake.settings.data_path()


def test_only_refs_phlo_made_for_a_try_are_copies(lake: DuckLakeResource) -> None:
    for action in (
        lambda: lake.create_lake_copy("main", source="main"),
        lambda: lake.create_lake_copy("dev", source="main"),
        lambda: lake.drop_lake_copy("main"),
    ):
        with pytest.raises(ValueError, match="not a private copy"):
            action()


def test_a_catalogue_that_cannot_be_copied_is_refused(lake: DuckLakeResource, ref: str) -> None:
    settings = lake.settings.model_copy(update={"ducklake_catalog": "mysql:host=db database=lake"})
    with pytest.raises(PhloConfigError, match="mysql catalogue cannot be copied"):
        copies.create_copy(settings, ref, source="main")
    assert copies.open_copies(settings) == []
