"""Live test: pgweb shows PostgreSQL in a fresh lakehouse, and can be made read-only.

Starts PostgreSQL and pgweb in a new project and asks pgweb the way its page
does. By default it may change the database. With ``PGWEB_READ_ONLY`` on,
PostgreSQL refuses each change, also from someone who switches pgweb's own
read-only session setting off.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import requests
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml
from phlo_testing.live import LiveProject, live_project, wait_until

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project("pgweb") as project:
        project.add("pgweb")
        project.start("postgres", "pgweb")
        project.psql(
            "create schema private;"
            "create table private.live_orders (id integer primary key);"
            "insert into private.live_orders values (1), (2);"
        )
        yield project


def _ask(project: LiveProject, sql: str) -> requests.Response:
    return requests.post(project.url("pgweb", "/api/query"), data={"query": sql}, timeout=30)


def _wait_for_user(project: LiveProject, name: str) -> None:
    def ask() -> bool:
        answer = _ask(project, "select current_user")
        assert answer.ok, answer.text
        assert answer.json()["rows"] == [[name]]
        return True

    assert wait_until(ask, describe=f"pgweb to sign in as {name}")


def _count(project: LiveProject) -> str:
    return project.psql("select count(*) from private.live_orders").strip()


def test_pgweb_changes_the_database_until_it_is_read_only(project: LiveProject) -> None:
    _wait_for_user(project, "phlo")
    assert _ask(project, "insert into private.live_orders values (3)").ok
    assert _count(project) == "3"

    config = load_yaml((project.directory / "phlo.yaml").read_text(encoding="utf-8"))
    config["env"] = {**(config.get("env") or {}), "PGWEB_READ_ONLY": "true"}
    project.write("phlo.yaml", dump_yaml(config))
    project.phlo("services", "init", "--force")
    project.start("pgweb")
    _wait_for_user(project, "pgweb_reader")
    read = _ask(project, "select count(*) from private.live_orders")
    assert read.json()["rows"] == [[3]], read.text

    unlock = "set default_transaction_read_only = off; "
    for change in (
        "insert into private.live_orders values (4)",
        unlock + "insert into private.live_orders values (4)",
        "begin read write; insert into private.live_orders values (4); commit",
        unlock + "create table public.mine (id integer)",
        "reset role; " + unlock + "alter table private.live_orders add column more integer",
    ):
        refused = _ask(project, change)
        assert not refused.ok, f"{change}: {refused.text}"
    assert _count(project) == "3"
