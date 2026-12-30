"""Live test: Hasura serves a published table from a fresh lakehouse.

Starts PostgreSQL and Hasura in a new project, publishes a mart table the
way a pipeline would, and reads it back through GraphQL.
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
    with live_project("hasura") as project:
        project.add("hasura")
        project.start("postgres", "hasura")
        project.psql(
            "create schema if not exists marts;"
            "create table marts.live_orders (id integer primary key, label text not null);"
            "insert into marts.live_orders values (1, 'first'), (2, 'second');"
        )
        yield project


def _graphql(project: LiveProject, query: str, *, admin: bool) -> dict:
    headers = {"x-hasura-admin-secret": project.secret("HASURA_ADMIN_SECRET")} if admin else {}
    response = requests.post(
        project.url("hasura", "/v1/graphql"), json={"query": query}, headers=headers, timeout=10
    )
    response.raise_for_status()
    return response.json()


def test_hasura_serves_a_published_table(project: LiveProject) -> None:
    project.phlo("hasura", "auto-setup", "--schema", "marts")

    def rows() -> list[dict]:
        body = _graphql(
            project, "{ marts_live_orders(order_by: {id: asc}) { id label } }", admin=True
        )
        assert "errors" not in body, body
        return body["data"]["marts_live_orders"]

    assert wait_until(rows, describe="Hasura to serve marts.live_orders") == [
        {"id": 1, "label": "first"},
        {"id": 2, "label": "second"},
    ]


def test_anyone_reads_published_tables_and_nothing_else(project: LiveProject) -> None:
    project.phlo("hasura", "auto-setup")
    body = _graphql(project, "{ marts_live_orders(order_by: {id: asc}) { label } }", admin=False)
    assert body == {"data": {"marts_live_orders": [{"label": "first"}, {"label": "second"}]}}

    fields = _graphql(project, "{ __schema { queryType { fields { name } } } }", admin=True)
    names = [field["name"] for field in fields["data"]["__schema"]["queryType"]["fields"]]
    assert all(name.startswith("marts_") for name in names), names


def test_hasura_refuses_a_wrong_admin_secret(project: LiveProject) -> None:
    response = requests.post(
        project.url("hasura", "/v1/metadata"),
        json={"type": "export_metadata", "args": {}},
        headers={"x-hasura-admin-secret": "not-the-secret"},
        timeout=10,
    )
    assert response.status_code in {401, 403}, response.text
    assert "marts_live_orders" not in response.text


def test_hasura_status_lists_the_tracked_table(project: LiveProject) -> None:
    project.phlo("hasura", "auto-setup", "--schema", "marts")
    assert "live_orders" in project.phlo("hasura", "status").stdout
