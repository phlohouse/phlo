"""A small project of assets built from specs, with its run database in a temporary folder."""

from __future__ import annotations

import os
import threading
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from phlo.capabilities.specs import AssetSpec, MaterializeResult, RunSpec

import phlo_dbos
from phlo_dbos import engine
from phlo_dbos.locks import FileLocks
from phlo_dbos.project import Project, plan_launch
from phlo_dbos.settings import DbosSettings
from phlo_dbos.store import Store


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

    def __init__(self, folder: Any) -> None:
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

    def leave(code: int) -> None:
        raise Left(code)

    def park(_calls: Any) -> None:
        # Until the test is over: a thread that stays would keep pytest from exiting.
        over.wait()
        raise SystemExit

    monkeypatch.setattr(engine, "_leave", leave)
    monkeypatch.setattr("phlo_dbos.calls.Calls.park", park)
    yield Left
    over.set()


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
