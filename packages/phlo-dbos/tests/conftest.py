"""A small project of assets built from specs, with its run database in a temporary folder."""

from __future__ import annotations

import ctypes
import gc
import logging
import os
import threading
import time
import uuid
from concurrent.futures import thread as executor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.specs import (
    AssetSpec,
    CapabilitySupport,
    CatalogSpec,
    MaterializeResult,
    RunSpec,
)
from phlo.hooks.bus import get_hook_bus
from phlo.infrastructure import clear_config_cache
from phlo.run_evidence.hooks import CoreRunEvidenceHookProvider

import phlo_dbos
from phlo_dbos import engine
from phlo_dbos.adapter import DbosOrchestratorAdapter
from phlo_dbos.calls import Calls
from phlo_dbos.locks import FileLocks
from phlo_dbos.project import Project, plan_launch
from phlo_dbos.settings import DbosSettings
from phlo_dbos.store import Store

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


def _asset(
    key: str,
    deps: tuple[str, ...] = (),
    body: Callable[[Any], Any] | None = None,
    checks: tuple[Any, ...] = (),
    partitions: Any = None,
    **run: Any,
) -> AssetSpec:
    """An asset that calls ``body`` and reports one written row."""

    def build(runtime: Any) -> Iterator[MaterializeResult]:
        if body is not None:
            body(runtime)
        yield MaterializeResult(metadata={"rows_inserted": 1})

    return AssetSpec(
        key=key,
        group="shop",
        description=None,
        deps=list(deps),
        partitions=partitions,
        checks=list(checks),
        run=RunSpec(fn=build, **run),
    )


class Shop:
    """Runs launches of a project in this process."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        url = f"sqlite:///{folder / 'runs.sqlite'}"
        self.settings = DbosSettings(phlo_dbos_database_url=url)
        self.store = Store(url)
        self.store.create()
        self.locks = FileLocks(folder / "locks")
        self.project = Project.from_specs([], [], [])
        self.events: list[dict[str, Any]] = []
        self._guard = threading.Lock()

    def add(self, *assets: AssetSpec) -> None:
        self.project = Project.from_specs([*self.project.assets.values(), *assets], [], [])

    def plan(self, *keys: str, partitions: tuple[str, ...] = (), **options: Any) -> str:
        """Record a launch and return its id."""
        launch_id = uuid.uuid4().hex
        plan = plan_launch(
            launch_id, self.project, keys, partitions, job="materialize", tags={}, **options
        )
        self.store.add_launch(launch_id, plan, origin="cli")
        return launch_id

    def run(self, launch_id: str) -> str:
        """Run a recorded launch to its end and return its state."""

        def emit(event: dict[str, Any]) -> None:
            with self._guard:
                self.events.append(event)

        with engine.claimed(self.locks, launch_id):
            return engine.run_launch(
                launch_id,
                project=self.project,
                store=self.store,
                locks=self.locks,
                emit=emit,
                settings=self.settings,
            )

    def states(self, launch_id: str) -> dict[str, str]:
        return {row["asset"]: row["state"] for row in self.store.assets_of(launch_id)}

    def errors(self, launch_id: str) -> dict[str, str]:
        return {
            row["asset"]: row["error"] for row in self.store.assets_of(launch_id) if row["error"]
        }


@pytest.fixture(autouse=True)
def _stores_are_closed(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Close every run database a test opened.

    The read model keeps its own open for the life of its process. Since Python 3.13
    a connection that is dropped open fails whichever test runs when it is collected.
    """
    opened: list[Store] = []
    create = Store.__init__

    def tracked(self: Store, *args: Any, **kwargs: Any) -> None:
        create(self, *args, **kwargs)
        opened.append(self)

    monkeypatch.setattr(Store, "__init__", tracked)
    yield
    for store in opened:
        store.close()


@pytest.fixture(autouse=True)
def _dbos_logs_to_this_tests_stderr() -> Iterator[None]:
    """Drop the log handler DBOS made for a test.

    It keeps the stderr of the test that first started DBOS, and a later test fails
    when that has been closed.
    """
    yield
    logger = logging.getLogger("dbos")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)


@pytest.fixture
def asset() -> Callable[..., AssetSpec]:
    """Makes assets for the project."""
    return _asset


class Left(BaseException):
    """Stands for the end of the process, with its exit code."""


@pytest.fixture
def leaving(monkeypatch) -> Iterator[type[Left]]:
    """Where a stopped launch would end the process, raise :class:`Left` instead."""
    over = threading.Event()
    stopped: list[engine.Session] = []
    before = set(threading.enumerate())

    def leave(code: int) -> None:
        if engine._session is not None:
            stopped.append(engine._session)
        raise Left(code)

    def park(_calls: Any) -> None:
        # Until the test is over: a thread that stays would keep pytest from exiting.
        over.wait()
        raise SystemExit

    monkeypatch.setattr(engine, "_leave", leave)
    # Not put back afterwards: a thread can get here just after its test has ended.
    Calls.park = park
    yield Left
    over.set()
    for session in stopped:
        # A unit that still waits for one before it would keep pytest from exiting too.
        for outcome in list(session._outcomes.values()):
            if not outcome.done():
                outcome.set_exception(SystemExit())
    # And so would a launch that asks DBOS for ever how such a unit ended, or whoever follows it.
    followers = {thread for thread in threading.enumerate() if "(follow)" in thread.name}
    ending = (set(executor._threads_queues) | followers) - before
    # Python loses an exception that reaches a thread inside a garbage collection callback,
    # which Hypothesis has, and pytest then fails the test for it. So collect none meanwhile.
    collecting = gc.isenabled()
    gc.disable()
    try:
        for thread in ending:
            if thread.is_alive() and thread.ident is not None:
                ctypes.pythonapi.PyThreadState_SetAsyncExc(
                    ctypes.c_ulong(thread.ident), ctypes.py_object(SystemExit)
                )
        for thread in followers - before:
            thread.join(timeout=5)
        # One that waits for work gets it only when Python ends, so do not wait for them all.
        soon = time.monotonic() + 0.5
        for thread in ending:
            thread.join(timeout=max(0.0, soon - time.monotonic()))
    finally:
        if collecting:
            gc.enable()


class Branches:
    """Refs that point at commits; a commit is what was written, and its parent."""

    def __init__(self) -> None:
        self.commits: dict[str, tuple[str | None, str]] = {"c0": (None, "start")}
        self.heads = {"main": "c0"}
        # What happens to the next merge: its answer or its request gets lost.
        self.trouble: str | None = None
        self._guard = threading.Lock()

    def write(self, ref: str, what: str) -> None:
        with self._guard:
            commit = f"c{len(self.commits)}"
            self.commits[commit] = (self.heads[ref], what)
            self.heads[ref] = commit

    def contents(self, ref: str) -> list[str]:
        written, commit = [], self.heads.get(ref)
        while commit is not None:
            commit, what = self.commits[commit]
            written.append(what)
        return written[-2::-1]

    def wap_backend_identity(self):
        return {"endpoint": "http://catalog:19120/api/v1", "warehouse": "lake"}

    def list_branches(self):
        old = datetime.now(UTC) - timedelta(days=365)
        return [
            SimpleNamespace(name=name, hash=head, created_at=old)
            for name, head in self.heads.items()
        ]

    def get_branch_hash(self, name):
        return self.heads.get(name)

    def create_branch(self, name, from_ref="main", *, from_hash=None):
        return self.heads.setdefault(name, from_hash or self.heads[from_ref])

    def merge_branch(
        self,
        source,
        target="main",
        *,
        message=None,
        expected_target_hash=None,
        expected_source_hash=None,
        commit_meta=None,
    ):
        with self._guard:
            if (self.heads[source], self.heads[target]) != (
                expected_source_hash,
                expected_target_hash,
            ):
                return False
            trouble, self.trouble = self.trouble, None
            if trouble != "request lost":
                self.heads[target] = self.heads[source]
            if trouble is not None:
                raise ConnectionError(f"the catalogue went away: {trouble}")
            return True

    def _history(self, commit):
        while commit is not None:
            yield commit
            commit = self.commits[commit][0]

    def rebase_branch(self, name, *, onto, expected_hash, onto_hash, message=None):
        """Replay a ref's writes on another, unless both wrote the same table."""
        with self._guard:
            assert (self.heads[name], self.heads[onto]) == (expected_hash, onto_hash)
            both = set(self._history(expected_hash)) & set(self._history(onto_hash))
            own, theirs = (
                [self.commits[c][1] for c in self._history(head) if c not in both]
                for head in (expected_hash, onto_hash)
            )
            if {what.split()[0] for what in own} & {what.split()[0] for what in theirs}:
                return None
            head = onto_hash
            for what in reversed(own):
                commit = f"c{len(self.commits)}"
                self.commits[commit] = (head, what)
                head = commit
            self.heads[name] = head
            return head

    def was_published(self, ref, *, source_hash, since_hash):
        for commit in self._history(self.heads[ref]):
            if commit in (source_hash, since_hash):
                return commit == source_hash
        return None

    def delete_branch(self, name, *, expected_hash=None):
        if expected_hash is not None and self.heads.get(name) != expected_hash:
            return False
        return self.heads.pop(name, None) is not None


def _only_catalog(catalog: Any, support: CapabilitySupport) -> Callable[..., Any]:
    def resolve(kind: str, *_args: Any, **_options: Any) -> Any:
        if kind != "catalog":
            return None
        return SimpleNamespace(name="branches", provider=catalog, support=support)

    return resolve


@pytest.fixture
def only_catalog() -> Callable[..., Any]:
    """Makes a capability lookup that finds one catalogue and nothing else."""
    return _only_catalog


@pytest.fixture
def lake_of(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[Shop], Branches]]:
    """Turns write-audit-publish on for a shop and returns its catalogue."""
    registry = get_capability_registry()

    def turn_on(shop: Shop) -> Branches:
        location = DbosOrchestratorAdapter().code_location()
        (shop.folder / "phlo.yaml").write_text(
            "name: shop\n"
            "environments:\n"
            f"  prod: {{nessie_ref: main, dagster_location: {location}}}\n"
            "wap: {enabled: true}\n",
            encoding="utf-8",
        )
        monkeypatch.chdir(shop.folder)
        monkeypatch.setenv("PHLO_PROJECT_PATH", str(shop.folder))
        monkeypatch.setenv("PHLO_PROJECT", "shop")
        monkeypatch.setenv("PHLO_ORCHESTRATOR", "dbos")
        monkeypatch.setattr(engine, "SETTLE_SECONDS", 0.2)
        clear_config_cache()
        # The recorder of run evidence keeps the store of the project it saw first.
        for hook in get_hook_bus()._ordered_hooks():
            recorder = getattr(hook.handler, "__self__", None)
            if isinstance(recorder, CoreRunEvidenceHookProvider):
                monkeypatch.setattr(recorder, "_store", None)
        catalog = Branches()
        registry.clear("catalog")
        support = CapabilitySupport(supports_refs=True, supports_promote=True)
        registry.register("catalog", CatalogSpec("branches", catalog, support=support))
        for module in ("launch", "promotion", "context"):
            monkeypatch.setattr(
                f"phlo.orchestrators.wap.{module}.resolve_capability",
                _only_catalog(catalog, support),
            )
        return catalog

    yield turn_on
    registry.clear("catalog")
    clear_config_cache()


@pytest.fixture
def shop(tmp_path, monkeypatch) -> Iterator[Shop]:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    shop = Shop(tmp_path)
    yield shop
    shop.locks.close()
    shop.store.close()


@pytest.fixture(autouse=True, scope="session")
def _measure_child_processes(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Count the coverage of launches and runners, which tests start as real processes."""
    data_file = os.environ.get("COVERAGE_FILE")
    if data_file is None:
        yield
        return
    from coverage import Coverage

    measuring = Coverage.current()
    # Coverage refuses to combine data that has branches with data that has none.
    branch = measuring is not None and bool(measuring.get_option("run:branch"))
    source = Path(phlo_dbos.__file__).resolve().parent
    config = tmp_path_factory.mktemp("coverage") / "coveragerc"
    config.write_text(
        f"[run]\nbranch = {branch}\nparallel = true\nsigterm = true\nsource = {source}\n",
        encoding="utf-8",
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("COVERAGE_PROCESS_START", str(config))
        # The processes run in the test's project, and CI's path is relative.
        patch.setenv("COVERAGE_FILE", str(Path(data_file).resolve()))
        yield


@pytest.fixture
def turn_off(tmp_path, monkeypatch):
    """Turns assets off in the project's files."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "descriptions").mkdir()

    def turn(*keys: str) -> None:
        for key in keys:
            text = f"table: {key}\nturned_off: true\n"
            (tmp_path / f"descriptions/{key.replace('/', '_')}.yml").write_text(text)

    return turn
