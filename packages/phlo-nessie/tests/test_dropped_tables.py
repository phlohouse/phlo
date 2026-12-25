"""Finding dropped tables in Nessie's commit log, and committing one again."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import requests
from phlo.capabilities import CatalogDroppedTables, DroppedTable, TableNameTaken

from phlo_nessie.resource import NessieResource

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def _table(name: str, content_id: str) -> dict:
    return {
        "type": "ICEBERG_TABLE",
        "id": content_id,
        "metadataLocation": f"s3://lake/{name}/metadata/1.json",
        "snapshotId": 10,
        "schemaId": 0,
    }


class FakeNessie:
    """A commit log that answers the calls that the resource makes of a real one."""

    def __init__(self) -> None:
        self.log: list[dict] = []
        self.states: list[dict[str, dict]] = [{}]
        self.asked: list[dict] = []
        self.taken_meanwhile = False

    def commit(self, *operations: dict, hours_ago: float = 0, **meta: object) -> str:
        state = dict(self.states[-1])
        for one in operations:
            key = ".".join(one["key"]["elements"])
            if one["type"] == "DELETE":
                del state[key]
            else:
                state[key] = {"id": f"new-{len(self.log)}", **one["content"]}
        self.log.append(
            {
                "commitMeta": {
                    "hash": f"h{len(self.log) + 1}",
                    "commitTime": (NOW - timedelta(hours=hours_ago)).isoformat(),
                    "parentCommitHashes": [f"h{len(self.log)}"],
                    "allProperties": {},
                    **meta,
                },
                "operations": [
                    {**one, "content": state[".".join(one["key"]["elements"])]}
                    if one["type"] == "PUT"
                    else one
                    for one in operations
                ],
            }
        )
        self.states.append(state)
        return f"h{len(self.log)}"

    def answer(self, method: str, url: str, *, retry: bool = True, **kwargs) -> requests.Response:
        path = url.removeprefix("http://nessie:19120/api/v2/trees/main")
        at = int(path[2:].split("/")[0]) if path.startswith("@h") else len(self.log)
        response = requests.Response()
        response.status_code = 200
        payload: dict = {}
        if path.endswith("/contents"):
            wanted = [".".join(one["elements"]) for one in kwargs["json"]["requestedKeys"]]
            payload["contents"] = [
                {"key": {"elements": key.split(".")}, "content": self.states[at][key]}
                for key in wanted
                if key in self.states[at]
            ]
        elif path.endswith("/history"):
            self.asked.append(kwargs["params"])
            payload = {"logEntries": self.log[:at][::-1], "hasMore": False}
        elif path.endswith("/history/commit"):
            if self.taken_meanwhile:
                self.commit(_put("raw.orders", "z"))
                response.status_code = 409
            else:
                body = kwargs["json"]
                self.commit(*body["operations"], **body["commitMeta"])
        else:
            payload = {"hash": f"h{len(self.log)}"}
        response.json = lambda: payload  # type: ignore[method-assign]  # reason: a canned answer
        return response


def _put(name: str, content_id: str) -> dict:
    return {
        "type": "PUT",
        "key": {"elements": name.split(".")},
        "content": _table(name, content_id),
    }


def _drop(name: str) -> dict:
    return {"type": "DELETE", "key": {"elements": name.split(".")}}


@pytest.fixture
def log(monkeypatch) -> FakeNessie:
    fake = FakeNessie()
    schema = {"type": "NAMESPACE", "elements": ["raw"]}
    fake.commit({"type": "PUT", "key": {"elements": ["raw"]}, "content": schema}, hours_ago=90)
    fake.commit(_put("raw.orders", "a"), hours_ago=80)
    fake.commit(_put("raw.items", "b"), hours_ago=70)
    monkeypatch.setattr(
        NessieResource, "_request", lambda _self, *args, **kw: fake.answer(*args, **kw)
    )
    return fake


@pytest.fixture
def nessie(log) -> NessieResource:
    return NessieResource("http://nessie:19120")


def test_a_drop_is_found_with_who_and_when(log, nessie) -> None:
    assert isinstance(nessie, CatalogDroppedTables)
    drop = log.commit(_drop("raw.orders"), hours_ago=5, authors=["", "ada"])
    log.commit(_drop("raw.items"), hours_ago=2)
    items, orders = nessie.dropped_tables()
    assert orders == DroppedTable(
        "raw.orders", drop, NOW - timedelta(hours=5), "ada", "s3://lake/raw.orders/metadata/1.json"
    )
    assert items.dropped_by is None
    recent = nessie.dropped_tables(since=NOW - timedelta(hours=3))
    assert [one.table for one in recent] == ["raw.items"]
    assert "timestamp('2026-12-25T09:00:00Z')" in log.asked[-1]["filter"]
    assert [one.table for one in nessie.dropped_tables(ignored="raw.items".__eq__)] == [
        "raw.orders"
    ]


def test_what_was_not_dropped_is_left_out(log, nessie) -> None:
    # A rename has the same content under another name in the same commit.
    log.commit(_drop("raw.orders"), _put("raw.sales", "a"))
    log.commit(_drop("raw.items"))
    log.commit(_put("raw.items", "c"))
    log.commit(_drop("raw.items"))
    view = {**_put("raw.v", "v"), "content": {"type": "ICEBERG_VIEW", "id": "v"}}
    log.commit(view)
    log.commit(_drop("raw.v"))
    # Of two drops of one name, only the last one counts.
    assert [(one.table, one.drop_id) for one in nessie.dropped_tables()] == [("raw.items", "h7")]


def test_a_table_comes_back_once_with_its_history(log, nessie) -> None:
    log.commit(_drop("raw.orders"))
    [dropped] = nessie.dropped_tables()
    nessie.restore_dropped_table(dropped, as_name="raw.orders", by="ada")
    meta, [put] = log.log[-1]["commitMeta"], log.log[-1]["operations"]
    assert (meta["message"], meta["authors"]) == ("Bring back raw.orders", ["ada"])
    # Nessie refuses the id of a name that is gone.
    assert put["content"] == {**_table("raw.orders", "a"), "id": "new-4"}
    assert list(nessie.dropped_tables()) == []
    # It is one version, because its rows are those from before the drop.
    assert [version.snapshot_id for version in nessie.table_versions("raw.orders")] == [10]
    with pytest.raises(LookupError, match="meanwhile"):
        nessie.restore_dropped_table(dropped, as_name="raw.orders")


def test_another_name_brings_its_schema_along(log, nessie) -> None:
    log.commit(_drop("raw.orders"))
    log.commit(_put("raw.orders", "c"))
    [dropped] = nessie.dropped_tables()
    assert nessie.names_in_use(["raw.orders", "old.orders"]) == {"raw.orders"}
    with pytest.raises(TableNameTaken, match="raw.orders already"):
        nessie.restore_dropped_table(dropped, as_name="raw.orders")
    nessie.restore_dropped_table(dropped, as_name="old.orders")
    assert [one["key"]["elements"] for one in log.log[-1]["operations"]] == [
        ["old"],
        ["old", "orders"],
    ]
    assert log.log[-1]["commitMeta"]["message"] == "Bring back raw.orders as old.orders"


def test_a_name_that_is_taken_at_the_last_moment_is_said(log, nessie) -> None:
    log.commit(_drop("raw.orders"))
    [dropped] = nessie.dropped_tables()
    log.taken_meanwhile = True
    with pytest.raises(TableNameTaken):
        nessie.restore_dropped_table(dropped, as_name="raw.orders")
