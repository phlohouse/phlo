"""What each ``phlo hasura`` command sends to Hasura and says about it."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
import requests
from click.testing import CliRunner, Result

from phlo_hasura.cli import hasura
from phlo_hasura.track import HasuraTableTracker

if TYPE_CHECKING:
    from pathlib import Path

TABLES = ["customers", "orders"]
KEYS = {
    "orders": [
        {
            "local_column": "customer_id",
            "ref_schema": "marts",
            "ref_table": "customers",
            "ref_column": "id",
        }
    ]
}


class Hasura:
    """Keep the metadata that the commands send, and refuse what they send twice."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.seen: set[str] = set()
        self.refused: set[str] = set()
        self.metadata: dict[str, Any] = {"version": 3, "sources": []}

    def request(self, method: str, url: str, **sent: Any) -> requests.Response:
        assert method == "POST"
        assert url.endswith("/v1/metadata")
        assert sent["headers"]["X-Hasura-Admin-Secret"] == "a-secret"
        call = sent["json"]
        self.calls.append(call)
        if call["type"] in self.refused:
            return self._answer(400, {"code": "not-exists", "error": "no such table"})
        if call["type"] == "export_metadata":
            return self._answer(200, self.metadata)
        if call["type"] == "replace_metadata":
            self.metadata = call["args"]["metadata"]
            return self._answer(200, {"message": "success"})
        args = {name: value for name, value in call["args"].items() if name != "permission"}
        name = json.dumps([call["type"].replace("_drop_", "_create_"), args], sort_keys=True)
        if "_drop_" in call["type"]:
            self.seen.remove(name)
        elif name in self.seen:
            return self._answer(400, {"code": "already-exists", "error": "already there"})
        else:
            self.seen.add(name)
        return self._answer(200, {"message": "success"})

    def sent(self, kind: str) -> list[dict[str, Any]]:
        return [call["args"] for call in self.calls if call["type"] == kind]

    @staticmethod
    def _answer(status: int, body: dict[str, Any]) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        return response


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Hasura:
    server = Hasura()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HASURA_ADMIN_SECRET", "a-secret")
    monkeypatch.setenv("POSTGRES_PASSWORD", "unused")
    monkeypatch.delenv("POSTGRES_MART_SCHEMA", raising=False)
    monkeypatch.setattr("phlo_hasura.client.requests.request", server.request)
    monkeypatch.setattr(HasuraTableTracker, "get_tables_in_schema", lambda _self, _schema: TABLES)
    monkeypatch.setattr(
        HasuraTableTracker,
        "get_foreign_keys",
        lambda _self, _schema, table: KEYS.get(table, []),
    )
    return server


def run(*arguments: str) -> Result:
    return CliRunner().invoke(hasura, arguments)


def data(result: Result) -> dict[str, Any]:
    """Return what a ``--json`` run printed, without the lines on stderr."""
    return json.loads(result.stdout)["data"]


def test_track_names_every_table_of_the_published_schema(server: Hasura) -> None:
    result = run("track")

    assert result.exit_code == 0, result.output
    assert "Tracked 2/2 tables" in result.output
    assert [(call["schema"], call["name"]) for call in server.sent("pg_track_table")] == [
        ("marts", "customers"),
        ("marts", "orders"),
    ]


def test_track_leaves_out_the_excluded_tables(server: Hasura) -> None:
    result = run("track", "--schema", "api", "--exclude", "orders", "--json")

    assert data(result) == {
        "schema": "api",
        "tracked": 1,
        "total": 1,
        "tables": {"customers": True},
    }
    assert [call["name"] for call in server.sent("pg_track_table")] == ["customers"]


def test_a_foreign_key_becomes_a_relationship_named_after_its_column(server: Hasura) -> None:
    result = run("relationships", "--json")

    assert data(result) == {
        "schema": "marts",
        "created": 1,
        "total": 1,
        "relationships": {"orders.customer": True},
    }
    assert server.sent("pg_create_object_relationship") == [
        {
            "table": {"schema": "marts", "name": "orders"},
            "name": "customer",
            "using": {"foreign_key_constraint_on": "customer_id"},
        }
    ]


def test_only_the_end_of_a_column_name_is_dropped(
    server: Hasura, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(KEYS, "orders", [{**KEYS["orders"][0], "local_column": "paid_identity_id"}])

    assert data(run("relationships", "--json"))["relationships"] == {"orders.paid_identity": True}


def test_every_reader_role_may_read_and_only_read(server: Hasura) -> None:
    result = run("permissions", "--json")

    assert data(result)["permissions"] == {
        "customers.anon": True,
        "customers.analyst": True,
        "orders.anon": True,
        "orders.analyst": True,
    }
    assert {call["type"] for call in server.calls} == {"pg_create_select_permission"}


@pytest.mark.parametrize(
    ("command", "refused", "said"),
    [
        ("track", "pg_track_table", "2 of 2 tables could not be configured"),
        ("relationships", "pg_create_object_relationship", "1 of 1 relationships could not"),
        ("permissions", "pg_create_select_permission", "4 of 4 permissions could not"),
        ("auto-setup", "pg_create_object_relationship", "1 of 1 relationships could not"),
    ],
)
@pytest.mark.parametrize("options", [(), ("--verbose",)])
def test_a_refusal_ends_the_command_with_a_failure(
    server: Hasura, command: str, refused: str, said: str, options: tuple[str, ...]
) -> None:
    server.refused = {refused}

    result = run(command, *options)

    assert result.exit_code == 1
    assert said in result.output


@pytest.mark.parametrize("command", ["track", "relationships", "permissions", "auto-setup"])
def test_what_is_there_already_counts_as_done(server: Hasura, command: str) -> None:
    first, second = run(command, "--verbose"), run(command, "--verbose")

    assert (first.exit_code, second.exit_code) == (0, 0), second.output
    assert first.stdout == second.stdout


def test_auto_setup_does_all_three_steps(server: Hasura) -> None:
    result = run("auto-setup")

    assert result.exit_code == 0, result.output
    assert "Tables: 2/2 configured in marts" in result.output
    assert "Relationships: 1/1 configured in marts" in result.output
    assert "Permissions: 4/4 configured in marts" in result.output


def test_auto_setup_names_what_failed(server: Hasura) -> None:
    server.refused = {"pg_create_object_relationship"}

    result = run("auto-setup", "--json")

    assert result.exit_code == 1
    assert data(result)["configured"] is False
    assert data(result)["failed"] == ["relationships:orders.customer"]


def test_export_and_apply_carry_the_metadata_over(server: Hasura, tmp_path: Path) -> None:
    kept = {"version": 3, "sources": [{"name": "default", "tables": []}]}
    server.metadata = kept
    file = str(tmp_path / "metadata.json")

    assert run("export", "--output", file).exit_code == 0
    server.metadata = {}
    result = run("apply", "--input", file, "--json")

    assert data(result) == {"applied_from": file}
    assert server.metadata == kept


def test_status_lists_tables_by_schema(server: Hasura) -> None:
    server.metadata["sources"] = [
        {
            "name": "default",
            "tables": [
                {"table": {"schema": "marts", "name": "orders"}},
                {"table": {"schema": "marts", "name": "customers"}},
                {"table": {"name": "people"}},
            ],
        },
        {"name": "elsewhere", "tables": [{"table": {"schema": "x", "name": "y"}}]},
    ]

    assert data(run("status", "--json")) == {
        "tracked": {"marts": ["customers", "orders"], "public": ["people"]}
    }
    assert "marts: 2 tables\n    - customers\n    - orders" in run("status").output


def test_the_file_replaces_a_permission_that_is_there(server: Hasura, tmp_path: Path) -> None:
    config = tmp_path / "permissions.yaml"
    config.write_text(
        """
tables:
  marts.orders:
    select:
      analyst: {columns: [id, total], filter: {region: {_eq: X-Hasura-Region}}}
      anon: false
    insert:
      loader: {check: {total: {_gt: 0}}, set: {source: shop}}
    update:
      loader: {columns: [total], filter: {open: {_eq: true}}, check: {total: {_gt: 0}}}
    delete:
      loader: {filter: {open: {_eq: true}}}
"""
    )

    first = run("sync-permissions", "--config", str(config))
    second = run("sync-permissions", "--config", str(config), "--json")

    assert "Set 4/4 permissions" in first.output
    assert data(second)["failed"] == []
    assert server.sent("pg_drop_select_permission") == [
        {"table": {"schema": "marts", "name": "orders"}, "role": "analyst"}
    ]
    permission = {
        kind: server.sent(f"pg_create_{kind}_permission")[-1]["permission"]
        for kind in ("select", "insert", "update", "delete")
    }
    assert permission == {
        "select": {
            "columns": ["id", "total"],
            "filter": {"region": {"_eq": "X-Hasura-Region"}},
            "allow_aggregations": True,
        },
        "insert": {"columns": "*", "check": {"total": {"_gt": 0}}, "set": {"source": "shop"}},
        "update": {
            "columns": ["total"],
            "filter": {"open": {"_eq": True}},
            "check": {"total": {"_gt": 0}},
        },
        "delete": {"filter": {"open": {"_eq": True}}},
    }


@pytest.mark.parametrize(
    "arguments",
    [
        ("track",),
        ("relationships",),
        ("permissions",),
        ("auto-setup",),
        ("export", "--output", "metadata.json"),
        ("status",),
    ],
)
def test_without_an_admin_secret_each_command_says_what_to_check(
    server: Hasura, monkeypatch: pytest.MonkeyPatch, arguments: tuple[str, ...]
) -> None:
    monkeypatch.delenv("HASURA_ADMIN_SECRET")

    result = run(*arguments)

    assert result.exit_code == 1
    assert "Run: phlo services status" in result.output
    assert server.calls == []


def test_a_file_that_is_no_permission_file_is_refused(server: Hasura, tmp_path: Path) -> None:
    config = tmp_path / "permissions.toml"
    config.write_text("")

    result = run("sync-permissions", "--config", str(config))

    assert result.exit_code == 1
    assert "could not sync Hasura permissions" in result.output
    assert server.calls == []
