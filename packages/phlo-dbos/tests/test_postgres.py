"""The run database and its locks on a real Postgres server."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

import pytest
import sqlalchemy as sa
from testcontainers.community.postgres import PostgresContainer

from phlo_dbos import engine
from phlo_dbos.locks import PostgresLocks, is_free
from phlo_dbos.settings import DbosSettings
from phlo_dbos.store import Store, asset_runs, launches

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    # In memory: these tests wait on short timeouts, which a slow disk would use up.
    with PostgresContainer("postgres:18-alpine", password="test").with_tmpfs_mount(
        "/var/lib/postgresql"
    ) as postgres:
        yield postgres.get_connection_url(driver=None)


@pytest.fixture
def url(server: str) -> str:
    return DbosSettings(phlo_dbos_database_url=server).database_url


def _run(shop, store: Store, launch: str) -> str:
    locks = engine.open_locks(store)
    try:
        with engine.claimed(locks, launch):
            return engine.run_launch(
                launch,
                project=shop.project,
                store=store,
                locks=locks,
                emit=lambda _event: None,
                settings=DbosSettings(phlo_dbos_database_url=store.url),
            )
    finally:
        locks.close()


def test_two_projects_share_a_database(shop, asset, url):
    seen = []
    shop.add(asset("a", body=lambda _runtime: seen.append(1)))
    plan = shop.store.launch(shop.plan("a"))["plan"]
    stores = [Store(url, name) for name in ("shop", "Shop 2")]
    for number, store in enumerate(stores):
        store.create()
        store.create()
        store.add_launch(f"launch-{number}", {**plan}, origin="cli")
    # Same run id in both schemas: DBOS's shared tables are told apart by launch.
    assert _run(shop, stores[0], "launch-0") == "success"
    assert stores[1].latest_assets() == {}
    assert seen == [1]
    assert engine.forget_expired(stores[0], DbosSettings()) == 0
    for store in stores:
        store.close()


def test_opening_the_database_does_not_deadlock_with_a_run_that_writes(url):
    store, other = Store(url, "shop"), Store(url, "shop")
    store.create()
    failed: list[Exception] = []

    def open_again() -> None:
        try:
            other.create()
        except sa.exc.OperationalError as error:
            failed.append(error)

    opening = threading.Thread(target=open_again)
    with store._db.begin() as run:
        run.execute(sa.update(launches).values(state="running"))
        opening.start()
        with store.engine.connect() as watcher:
            deadline = time.monotonic() + 10
            while not watcher.execute(
                sa.text("SELECT 1 FROM pg_locks WHERE NOT granted AND mode = 'ShareLock'")
            ).first():
                assert time.monotonic() < deadline
                time.sleep(0.02)
        run.execute(sa.update(asset_runs).values(state="running"))
    opening.join(10)
    assert not opening.is_alive()
    assert failed == []
    store.close()
    other.close()


def test_a_lost_connection_frees_the_locks_and_is_noticed(url, monkeypatch):
    monkeypatch.setattr("phlo_dbos.locks.PING_SECONDS", 0.1)
    lost = threading.Event()
    mine, other = sa.create_engine(url), sa.create_engine(url)
    holder = PostgresLocks(mine, "shop", lost.set)
    watcher = PostgresLocks(other, "shop", lambda: None)
    elsewhere = PostgresLocks(other, "another", lambda: None)
    assert holder.acquire("asset:a") and not holder.acquire("asset:a")
    assert not is_free(watcher, "asset:a")
    assert is_free(elsewhere, "asset:a")
    with other.connect() as admin:
        admin.execute(
            sa.text(
                "SELECT pg_terminate_backend(pid) FROM pg_locks "
                "WHERE locktype = 'advisory' AND pid <> pg_backend_pid()"
            )
        )
    assert lost.wait(10)
    deadline = time.monotonic() + 10
    while not is_free(watcher, "asset:a"):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    for locks in (watcher, elsewhere):
        locks.close()
    mine.dispose()
    other.dispose()
