"""Live test: Superset queries the lakehouse from a fresh project.

Starts Superset with the storage, catalogue and query services, signs in
with the generated admin password and runs a query through the Trino
connection that Superset's start-up hook registers. Nothing is configured
in the Superset UI.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import requests
from phlo_testing.live import LiveProject, live_project, wait_until

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project("superset") as project:
        project.start("postgres", "minio", "minio-setup", "nessie", "trino", "superset")
        for statement in (
            "create schema if not exists iceberg.live",
            "create table iceberg.live.orders as "
            "select * from (values (1, 'first'), (2, 'second')) as t(id, label)",
        ):
            project.phlo("trino", "--", "--execute", statement)
        yield project


def _sign_in(project: LiveProject, password: str) -> requests.Response:
    return requests.post(
        project.url("superset", "/api/v1/security/login"),
        json={"username": "admin", "password": password, "provider": "db", "refresh": False},
        timeout=30,
    )


@pytest.fixture(scope="module")
def session(project: LiveProject) -> requests.Session:
    def token() -> str | None:
        response = _sign_in(project, project.secret("SUPERSET_ADMIN_PASSWORD"))
        return response.json().get("access_token") if response.ok else None

    session = requests.Session()
    access_token = wait_until(token, timeout=600, describe="Superset to accept the admin sign-in")
    session.headers["Authorization"] = f"Bearer {access_token}"
    csrf = session.get(project.url("superset", "/api/v1/security/csrf_token/"), timeout=30)
    csrf.raise_for_status()
    session.headers["X-CSRFToken"] = csrf.json()["result"]
    session.headers["Referer"] = project.url("superset", "/")
    return session


def _lakehouse_database(project: LiveProject, session: requests.Session) -> dict | None:
    response = session.get(project.url("superset", "/api/v1/database/"), timeout=30)
    response.raise_for_status()
    for database in response.json()["result"]:
        if database["backend"] == "trino":
            return database
    return None


def test_start_up_registers_the_lakehouse_connection(
    project: LiveProject, session: requests.Session
) -> None:
    database = wait_until(
        lambda: _lakehouse_database(project, session),
        timeout=180,
        describe="Superset to list the Trino connection",
    )
    assert database["database_name"] == "iceberg"


def test_superset_reads_a_lakehouse_table(project: LiveProject, session: requests.Session) -> None:
    database = wait_until(lambda: _lakehouse_database(project, session), timeout=180)
    response = session.post(
        project.url("superset", "/api/v1/sqllab/execute/"),
        json={
            "database_id": database["id"],
            "sql": "select id, label from live.orders order by id",
            "runAsync": False,
        },
        timeout=120,
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"] == [
        {"id": 1, "label": "first"},
        {"id": 2, "label": "second"},
    ]


def test_superset_refuses_a_wrong_password(project: LiveProject) -> None:
    assert _sign_in(project, "not-the-password").status_code == 401
