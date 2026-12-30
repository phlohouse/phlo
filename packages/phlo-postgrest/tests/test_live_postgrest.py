"""Live test: PostgREST serves a published table from a fresh lakehouse.

Starts PostgreSQL and PostgREST in a new project, publishes a mart table
the way a pipeline would, and reads it back over REST as the anonymous
role, which may read but not write.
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
    with live_project("postgrest") as project:
        project.add("postgrest")
        project.start("postgres", "postgrest")
        project.psql(
            "create table marts.live_orders (id integer primary key, label text not null);"
            "insert into marts.live_orders values (1, 'first'), (2, 'second');"
        )
        yield project


def test_postgrest_serves_a_published_table(project: LiveProject) -> None:
    def rows() -> list[dict]:
        response = requests.get(project.url("postgrest", "/live_orders?order=id.asc"), timeout=10)
        assert response.status_code == 200, response.text
        return response.json()

    assert wait_until(rows, describe="PostgREST to serve marts.live_orders") == [
        {"id": 1, "label": "first"},
        {"id": 2, "label": "second"},
    ]


def test_postgrest_follows_changed_and_dropped_tables(project: LiveProject) -> None:
    def answers(status: int) -> bool:
        response = requests.get(project.url("postgrest", "/live_changes"), timeout=10)
        assert response.status_code == status, response.text
        return True

    project.psql("create table marts.live_changes (id integer);")
    wait_until(lambda: answers(200), describe="PostgREST to serve a new table")
    project.psql("drop table marts.live_changes;")
    wait_until(lambda: answers(404), describe="PostgREST to forget a dropped table")


def test_postgrest_filters_rows(project: LiveProject) -> None:
    response = requests.get(project.url("postgrest", "/live_orders?label=eq.second"), timeout=10)
    assert response.status_code == 200, response.text
    assert response.json() == [{"id": 2, "label": "second"}]


def test_anonymous_requests_cannot_write(project: LiveProject) -> None:
    response = requests.post(
        project.url("postgrest", "/live_orders"), json={"id": 3, "label": "third"}, timeout=10
    )
    assert response.status_code in {401, 403}, response.text
    assert project.psql("select count(*) from marts.live_orders").strip() == "2"
