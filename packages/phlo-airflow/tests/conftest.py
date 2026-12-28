"""Airflow's own tables, for tests that would prove nothing against a fake session."""

from __future__ import annotations

import json
from contextlib import contextmanager
from uuid import uuid4

import pytest


@pytest.fixture
def airflow_db(tmp_path, monkeypatch):
    """Airflow's real tables, empty, in a throwaway database."""
    import airflow.utils.session
    from airflow.models import import_all_models
    from airflow.models.base import Base
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    import_all_models()
    monkeypatch.setenv("AIRFLOW_HOME", str(tmp_path))
    engine = create_engine(f"sqlite:///{tmp_path}/airflow.db")
    Base.metadata.create_all(engine)

    @contextmanager
    def create_session():
        with Session(engine) as opened:
            yield opened
            opened.commit()

    monkeypatch.setattr(airflow.utils.session, "create_session", create_session)
    with Session(engine) as opened:
        yield opened
    engine.dispose()


@pytest.fixture
def add_task():
    """Store one finished materialize task with the XComs it pushed."""

    def add(session, dag_id, run_id, xcoms, *, at, state="failed"):
        from airflow.models.dagrun import DagRun
        from airflow.models.taskinstance import TaskInstance
        from airflow.models.xcom import XComModelV2
        from sqlalchemy import insert

        run = {"dag_id": dag_id, "run_id": run_id, "state": state}
        task_id = uuid4()
        session.execute(insert(DagRun).values(**run, run_type="manual", run_after=at))
        session.execute(
            insert(TaskInstance).values(
                **run,
                id=task_id,
                task_id="materialize",
                pool="default_pool",
                pool_slots=1,
                try_number=1,
            )
        )
        session.add_all(
            XComModelV2(task_instance_id=task_id, key=key, value=json.dumps(value), timestamp=at)
            for key, value in xcoms.items()
        )
        session.commit()

    return add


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
