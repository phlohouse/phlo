"""Everything `phlo connect` prints and answers, compared whole."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.cli.commands import connect
from phlo.cli.commands.connect import connect_cmd
from phlo.config import query_auth
from phlo.connect import (
    ClientRecipe,
    ConnectClient,
    ConnectCredential,
    ConnectEndpoint,
    ConnectPlan,
)
from phlo.connect.model import RecipeField, secret_ref
from phlo.connect.plan import ClientEntry
from phlo.secret_rotation import RotationError

Shown = Callable[..., str]

TRINO = ConnectEndpoint(
    name="trino",
    protocol="trino",
    title="Trino SQL",
    url="https://localhost:10005",
    credential=ConnectCredential("password", "read", "phlo-reader", "READER_PASSWORD"),
    host="localhost",
    port=10005,
    tls=True,
    properties={"catalog": "iceberg"},
    ca_file="/p/ca.crt",
    warnings=("Only this computer reaches it.",),
    hints=("Turn on the reader.",),
)
FILES = ConnectEndpoint(
    name="lake",
    protocol="ducklake",
    title="Lake files",
    url=f"postgres://me:{secret_ref('LAKE_KEY')}@db/lake",
    credential=ConnectCredential("file", "write"),
)


def client(name: str, title: str, category: Any, **more: Any) -> ConnectClient:
    return ConnectClient(name=name, title=title, category=category, routes={}, **more)


FULL = ClientEntry(
    client("dbeaver", "DBeaver", "sql", description="A SQL client.", docs_url="https://db.example"),
    recipe=ClientRecipe(
        endpoint="trino",
        steps=("Open it.", f"Type {secret_ref('READER_PASSWORD')}."),
        fields=(RecipeField("Host", "localhost"), RecipeField("Password", secret_ref("LAKE_KEY"))),
        snippet=f"connect {secret_ref('READER_PASSWORD')}\n\n",
        snippet_language="sql",
        notes=("Needs version 24.",),
    ),
)
BARE = ClientEntry(
    client("duckdb", "DuckDB", "engine"), recipe=ClientRecipe(endpoint="gone", steps=("Attach.",))
)
UNABLE = ClientEntry(
    client("bi", "Power BI", "bi"), unavailable="it needs Trino", advice="Export the data instead."
)
HELPLESS = ClientEntry(client("xl", "Excel", "bi"), unavailable="it needs Trino")


@pytest.fixture
def plan(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    parts: dict[str, Any] = {
        "endpoints": (TRINO, FILES),
        "clients": (FULL, BARE, UNABLE, HELPLESS),
        "reader_requested": True,
        "problems": ("nessie: no port",),
    }
    monkeypatch.setattr(connect, "connect_plan", lambda _root: ConnectPlan(**parts))
    return parts


def test_what_there_is(shown: Shown, plan: dict[str, Any]) -> None:
    assert (
        shown(connect_cmd)
        == """\
[0]
Trino SQL
  Address   https://localhost:10005
  Sign-in   user and password as phlo-reader, read access
  Trust     /p/ca.crt
  Note      Only this computer reaches it.
            Turn on the reader.

Lake files
  Address   postgres://me:<LAKE_KEY>@db/lake
  Sign-in   file access, write access

  ! nessie: no port
Tool     Name      Kind        Through
bi       Power BI  BI tool     not available: it needs Trino
xl       Excel     BI tool     not available: it needs Trino
dbeaver  DBeaver   SQL client  trino
duckdb   DuckDB    engine      gone

  phlo connect TOOL   see its values and steps
"""
    )
    assert (
        shown(connect_cmd, "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.clients = [{"advice": null, "category": "sql", "description": "A SQL client.", "docs_url": "https://db.example", "name": "dbeaver", "protocols": [], "recipe": {"endpoint": "trino", "fields": [{"label": "Host", "value": "localhost"}, {"label": "Password", "value": "<LAKE_KEY>"}], "notes": ["Needs version 24."], "secrets": ["LAKE_KEY", "READER_PASSWORD"], "snippet": "connect <READER_PASSWORD>\\n\\n", "snippet_language": "sql", "steps": ["Open it.", "Type <READER_PASSWORD>."]}, "title": "DBeaver", "unavailable": null}, {"advice": null, "category": "engine", "description": "", "docs_url": null, "name": "duckdb", "protocols": [], "recipe": {"endpoint": "gone", "fields": [], "notes": [], "secrets": [], "snippet": null, "snippet_language": null, "steps": ["Attach."]}, "title": "DuckDB", "unavailable": null}, {"advice": "Export the data instead.", "category": "bi", "description": "", "docs_url": null, "name": "bi", "protocols": [], "recipe": null, "title": "Power BI", "unavailable": "it needs Trino"}, {"advice": null, "category": "bi", "description": "", "docs_url": null, "name": "xl", "protocols": [], "recipe": null, "title": "Excel", "unavailable": "it needs Trino"}]
data.endpoints = [{"ca_file": "/p/ca.crt", "credential": {"access": "read", "secret": "READER_PASSWORD", "sign_in": "password", "user": "phlo-reader"}, "hints": ["Turn on the reader."], "host": "localhost", "name": "trino", "port": 10005, "properties": {"catalog": "iceberg"}, "protocol": "trino", "title": "Trino SQL", "tls": true, "url": "https://localhost:10005", "warnings": ["Only this computer reaches it."]}, {"ca_file": null, "credential": {"access": "write", "secret": null, "sign_in": "file", "user": null}, "hints": [], "host": null, "name": "lake", "port": null, "properties": {}, "protocol": "ducklake", "title": "Lake files", "tls": false, "url": "postgres://me:<LAKE_KEY>@db/lake", "warnings": []}]
data.problems = ["nessie: no port"]
data.query_auth = false
data.reader = true
"""
    )
    plan.update(endpoints=(), clients=(BARE,), problems=())
    assert (
        shown(connect_cmd)
        == """\
[0]
Tool    Name    Kind    Through
duckdb  DuckDB  engine  gone

✗ This project publishes no address for tools outside the stack

  phlo services init    set its services up
  phlo services start   start them
"""
    )


def test_how_a_tool_connects(
    shown: Shown, plan: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (
        shown(connect_cmd, "DBeaver")
        == """\
[0]
DBeaver  through Trino SQL
A SQL client.

  Host       localhost
  Password   <LAKE_KEY>

1. Open it.
2. Type <READER_PASSWORD>.

connect <READER_PASSWORD>

Needs version 24.
Turn on the reader.

  ! Only this computer reaches it.

  phlo connect dbeaver --show-secrets   see this with the secrets filled in
  phlo secrets get LAKE_KEY             see <LAKE_KEY>
  phlo secrets get READER_PASSWORD      see <READER_PASSWORD>

Docs: https://db.example
"""
    )
    assert (
        shown(connect_cmd, "duckdb")
        == """\
[0]
DuckDB  through gone

1. Attach.
"""
    )
    assert (
        shown(connect_cmd, "duckdb", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.client = {"advice": null, "category": "engine", "description": "", "docs_url": null, "name": "duckdb", "protocols": [], "recipe": {"endpoint": "gone", "fields": [], "notes": [], "secrets": [], "snippet": null, "snippet_language": null, "steps": ["Attach."]}, "title": "DuckDB", "unavailable": null}
data.endpoint = null
"""
    )
    secrets = {"READER_PASSWORD": "hunter2", "LAKE_KEY": "opensesame", "OTHER": "x"}
    monkeypatch.setattr(
        "phlo.config.project_secrets.read_project_secrets", lambda _folder: dict(secrets)
    )
    assert (
        shown(connect_cmd, "dbeaver", "--show-secrets")
        == """\
[0]
DBeaver  through Trino SQL
A SQL client.

  Host       localhost
  Password   opensesame

1. Open it.
2. Type hunter2.

connect hunter2

Needs version 24.
Turn on the reader.

  ! Only this computer reaches it.

Docs: https://db.example
"""
    )
    assert (
        shown(connect_cmd, "dbeaver", "--show-secrets", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.client = {"advice": null, "category": "sql", "description": "A SQL client.", "docs_url": "https://db.example", "name": "dbeaver", "protocols": [], "recipe": {"endpoint": "trino", "fields": [{"label": "Host", "value": "localhost"}, {"label": "Password", "value": "opensesame"}], "notes": ["Needs version 24."], "secrets": ["LAKE_KEY", "READER_PASSWORD"], "snippet": "connect hunter2\\n\\n", "snippet_language": "sql", "steps": ["Open it.", "Type hunter2."]}, "title": "DBeaver", "unavailable": null}
data.endpoint = {"ca_file": "/p/ca.crt", "credential": {"access": "read", "secret": "READER_PASSWORD", "sign_in": "password", "user": "phlo-reader"}, "hints": ["Turn on the reader."], "host": "localhost", "name": "trino", "port": 10005, "properties": {"catalog": "iceberg"}, "protocol": "trino", "title": "Trino SQL", "tls": true, "url": "https://localhost:10005", "warnings": ["Only this computer reaches it."]}
"""
    )
    assert connect._read_secrets(["LAKE_KEY", "ABSENT"]) == {"LAKE_KEY": "opensesame"}


def test_a_tool_that_cannot(shown: Shown, plan: dict[str, Any]) -> None:
    assert (
        shown(connect_cmd, "bi")
        == """\
[1]
! ✗ Power BI cannot connect to this stack: it needs Trino. Export the data instead.
"""
    )
    assert (
        shown(connect_cmd, "xl")
        == """\
[1]
! ✗ Excel cannot connect to this stack: it needs Trino
"""
    )
    assert (
        shown(connect_cmd, "bi", "--json")
        == """\
[1]
! {"data": null, "errors": ["Power BI cannot connect to this stack: it needs Trino. Export the data instead."], "exit_code": 1, "next_steps": [], "reason_code": "unavailable", "schema_version": 1, "status": "error", "warnings": []}
"""
    )
    assert (
        shown(connect_cmd, "tableau")
        == """\
[1]
! ✗ Unknown tool 'tableau'. Known tools: dbeaver, duckdb, bi, xl.
"""
    )
    assert "unknown_tool" in shown(connect_cmd, "tableau", "--json")


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The running stack, and what the switches did to it."""
    context = SimpleNamespace(services={})
    state = SimpleNamespace(
        context=context,
        running={"trino", "nessie"},
        created=["trino", "nessie"],
        generated=True,
        started=[],
        orphans=[],
    )
    compose = SimpleNamespace(
        running_services=lambda: state.running,
        created_services=lambda: state.created,
        remove_orphans=state.orphans.append,
    )
    monkeypatch.setattr(connect, "stack", lambda: compose)
    monkeypatch.setattr(connect, "regenerate", lambda _config: state.generated)
    monkeypatch.setattr(
        connect,
        "bring_up",
        lambda names, output_json, new=False: state.started.append((list(names), new)),
    )
    monkeypatch.setattr(connect, "_catalog_services", lambda: ["reader", "reader-setup"])
    monkeypatch.setattr("phlo.connect.context.load_context", lambda _root: context)
    monkeypatch.setattr(query_auth, "project_query_auth_enabled", lambda _config: True)
    return state


def identities(**more: Any) -> dict[str, Any]:
    from phlo.plugins.compose.query_auth import IDENTITIES_CONFIG

    return {"configs": ["plain", {"source": "other"}, {"source": IDENTITIES_CONFIG}], **more}


def test_the_catalogue_switch(shown: Shown, stack: SimpleNamespace, tmp_path: Path) -> None:
    stack.context.services = {"reader": {}, "trino": {}}
    assert (
        shown(connect_cmd, "--catalog", "on")
        == """\
[0]
Turning the read-only catalogue on
✓ Engines can now read tables through the read-only catalogue

  Setting   connect.catalog: true in phlo.yaml

  phlo connect TOOL   see its steps
"""
    )
    assert "connect" in (tmp_path / "phlo.yaml").read_text()
    assert stack.started == [(["reader"], True)]
    stack.running.add("reader")
    assert (
        shown(connect_cmd, "--catalog", "on")
        == """\
[0]
Turning the read-only catalogue on
✓ connect.catalog is on already
"""
    )
    assert (
        shown(connect_cmd, "--catalog", "on", "--no-restart", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.catalog = true
"""
    )
    assert len(stack.started) == 1 and stack.orphans == []
    assert (
        shown(connect_cmd, "--catalog", "off", "--no-restart")
        == """\
[0]
Turning the read-only catalogue off
✓ The read-only catalogue is gone, with what read through it

  Setting   connect.catalog: false in phlo.yaml

  phlo services start   apply it
"""
    )
    assert "connect" not in (tmp_path / "phlo.yaml").read_text()
    assert stack.orphans == []
    shown(connect_cmd, "--catalog", "off")
    assert stack.orphans == ["nessie"]


def test_the_catalogue_of_a_stack_that_is_not_there(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    stack.context.services = {"reader": {}}
    stack.running = set()
    shown(connect_cmd, "--catalog", "on")
    stack.running, stack.generated = {"trino"}, False
    shown(connect_cmd, "--catalog", "on")
    assert stack.started == []
    stack.generated = True

    def refuse(_name: str) -> None:
        raise RotationError("it does not stop")

    monkeypatch.setattr(stack, "orphans", SimpleNamespace(append=refuse))
    monkeypatch.setattr(
        connect,
        "stack",
        lambda: SimpleNamespace(running_services=lambda: ["b", "a"], remove_orphans=refuse),
    )
    assert "! ✗ it does not stop\n" in shown(connect_cmd, "--catalog", "off")


def test_the_reader_switch(shown: Shown, stack: SimpleNamespace, tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\nconnect: {catalog: true}\n")
    stack.context.services = {
        "trino": identities(depends_on=["nessie"]),
        "asleep": identities(),
        "nessie": {},
    }
    assert (
        shown(connect_cmd, "--reader", "on")
        == """\
[0]
Turning phlo-reader on
✓ Tools can now sign in as phlo-reader

  Setting   connect.reader: true in phlo.yaml

  phlo connect TOOL   see its steps
"""
    )
    assert stack.started == [(["trino"], False)]
    assert (
        shown(connect_cmd, "--reader", "off", "--no-restart")
        == """\
[0]
Turning phlo-reader off
✓ phlo-reader is gone, and tools can no longer sign in with it

  Setting   connect.reader: false in phlo.yaml

  phlo services restart   apply it to trino
"""
    )
    assert "catalog: true" in (tmp_path / "phlo.yaml").read_text()
    assert (
        shown(connect_cmd, "--reader", "on", "--no-restart", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.reader = true
data.restarted = false
"""
    )
    assert len(stack.started) == 1
    # The certificates come from a setup job that has never run, two services away.
    stack.context.services["nessie"] = {"depends_on": {"certificates": {}}}
    assert (
        shown(connect_cmd, "--reader", "off", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.reader = false
data.restarted = true
"""
    )
    assert stack.started[1:] == [(["nessie", "trino"], True), (["trino"], False)]


def test_the_reader_of_a_stack_that_is_not_there(shown: Shown, stack: SimpleNamespace) -> None:
    stack.context.services = {"trino": identities(), "nessie": {}}
    stack.generated = False
    shown(connect_cmd, "--reader", "on")
    stack.generated, stack.running = True, {"nessie"}
    said = shown(connect_cmd, "--reader", "off", "--no-restart")
    assert "phlo services restart" not in said and "✓ phlo-reader is gone" in said
    assert stack.started == []


def test_switches_that_are_refused(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert "Use --reader or --catalog on its own" in shown(connect_cmd, "bi", "--reader", "on")
    both = ("--reader", "on", "--catalog", "on", "--json")
    assert '"reason_code": "usage"' in shown(connect_cmd, *both)
    monkeypatch.setattr(query_auth, "project_query_auth_enabled", lambda _config: False)
    assert (
        shown(connect_cmd, "--reader", "on")
        == """\
[1]
Turning phlo-reader on
! ✗ The read-only identity needs query sign-in: without it Trino checks no password
!
!   phlo services init --query-auth
"""
    )
    assert (
        shown(connect_cmd, "--reader", "off")
        == """\
[0]
Turning phlo-reader off
✓ connect.reader is off already
"""
    )
    monkeypatch.setattr(connect, "_catalog_services", list)
    assert (
        shown(connect_cmd, "--catalog", "on")
        == """\
[1]
Turning the read-only catalogue on
! ✗ No installed package provides a read-only catalogue: install phlo-nessie
"""
    )
    before = (tmp_path / "phlo.yaml").read_text()
    assert before == "name: shop\n"
    (tmp_path / "phlo.yaml").unlink()
    assert (
        shown(connect_cmd, "--catalog", "on")
        == """\
[1]
Turning the read-only catalogue on
! ✗ No phlo.yaml here: run phlo connect in a phlo project
"""
    )
