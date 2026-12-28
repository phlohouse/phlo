"""Which Trino reports count as observed usage, and what is stored of them, without a database."""

from __future__ import annotations

import base64
import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import psycopg2
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from phlo_api import usage
from phlo_api.errors import BackendUnavailableError

NOW = datetime.now(UTC).replace(microsecond=0)
VERSION = "0" * 64
BINDINGS = {("lake_prod", VERSION): ("prod", "main")}


def _properties(ref: str) -> dict[str, str]:
    return {
        "connector.name": "iceberg",
        "iceberg.catalog.type": "nessie",
        "iceberg.nessie-catalog.uri": "http://nessie:19120/api/v2",
        "iceberg.nessie-catalog.ref": ref,
    }


def _source(subject: str = "listener") -> dict[str, Any]:
    return {
        "service_subject": subject,
        "catalogs": {
            "prod": {"catalog": "lake_prod", "properties": _properties("main")},
            "staging": {"catalog": "lake_stage", "properties": _properties("candidate")},
        },
    }


@pytest.fixture(autouse=True)
def configure(monkeypatch: pytest.MonkeyPatch):
    environments = {
        "prod": {"dagster_location": "prod", "nessie_ref": "main"},
        "staging": {"dagster_location": "stage", "nessie_ref": "candidate"},
    }
    monkeypatch.setenv("PHLO_V1_ENVIRONMENTS", json.dumps(environments))

    def configure(value: Any) -> None:
        text = value if isinstance(value, str) else json.dumps(value)
        monkeypatch.setenv("PHLO_V1_USAGE_TRINO_SOURCES", text)

    configure({"cluster": _source()})
    return configure


# -- which sources are configured --------------------------------------------------------


def test_each_catalog_of_a_source_stands_for_one_environment() -> None:
    subject, bindings = usage._sources()["cluster"]
    assert subject == "listener"
    assert bindings == {
        ("lake_prod", usage.catalog_version("lake_prod", _properties("main"))): ("prod", "main"),
        ("lake_stage", usage.catalog_version("lake_stage", _properties("candidate"))): (
            "staging",
            "candidate",
        ),
    }


def _changed(path: list[str], value: Any) -> dict[str, Any]:
    source = _source()
    target = source
    for key in path[:-1]:
        target = target[key]
    if value is KeyError:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return {"cluster": source}


_PROD = ["catalogs", "prod"]
_PROPERTIES = [*_PROD, "properties"]


@pytest.mark.parametrize(
    "config",
    [
        "{",
        "[]",
        {},
        {f"cluster{number}": _source(f"listener{number}") for number in range(9)},
        {"Cluster": _source()},
        {"cluster": "listener"},
        # Two sources with one subject could each report for the other.
        {"one": _source(), "two": _source()},
        _changed(["extra"], 1),
        _changed(["service_subject"], KeyError),
        _changed(["service_subject"], ""),
        _changed(["service_subject"], 7),
        _changed(["catalogs"], []),
        _changed([*_PROD], KeyError),
        _changed([*_PROD], "lake_prod"),
        _changed([*_PROD, "extra"], 1),
        _changed([*_PROD, "catalog"], "Lake"),
        _changed([*_PROD, "catalog"], 5),
        _changed([*_PROD, "catalog"], "lake_stage"),
        _changed(_PROPERTIES, []),
        _changed(_PROPERTIES, {f"key{number}": "x" for number in range(51)}),
        _changed([*_PROPERTIES, "connector.name"], KeyError),
        _changed([*_PROPERTIES, "connector.name"], "delta_lake"),
        _changed([*_PROPERTIES, "iceberg.nessie-catalog.ref"], "candidate"),
        _changed([*_PROPERTIES, "iceberg.nessie-catalog.uri"], "nessie:19120"),
        _changed([*_PROPERTIES, "s3.region"], ""),
        _changed([*_PROPERTIES, "s3.region"], 1),
        _changed([*_PROPERTIES, "s3.region"], "x" * 2049),
        _changed([*_PROPERTIES, "s3.region"], "${ENV:REGION}"),
        _changed([*_PROPERTIES, ""], "x"),
        _changed([*_PROPERTIES, "é"], "x"),
        _changed([*_PROPERTIES, "k" * 129], "x"),
        *(
            _changed([*_PROPERTIES, name], "x")
            for name in ("db.Password", "client-secret", "s3.session-token", "s3.aws-access-key")
        ),
    ],
)
def test_one_wrong_part_of_the_sources_turns_them_all_off(configure, config) -> None:
    configure(config)
    with pytest.raises(BackendUnavailableError, match="sources are not configured"):
        usage._sources()


def test_the_largest_allowed_sources_are_accepted(configure) -> None:
    config = {f"cluster{number}": _source(f"listener{number}") for number in range(8)}
    properties = config["cluster0"]["catalogs"]["prod"]["properties"]
    properties["k" * 128] = "v" * 2048
    properties.update({f"key{number}": "x" for number in range(50 - len(properties))})
    configure(config)
    assert len(usage._sources()) == 8


# -- which events are believed -----------------------------------------------------------


def _input(**changes: Any) -> dict[str, Any]:
    return {
        "catalogName": "lake_prod",
        "catalogVersion": VERSION,
        "schema": "warehouse",
        "table": "orders",
        "connectorName": "iceberg",
    } | changes


def _event(inputs: Any = None, **changes: Any) -> dict[str, Any]:
    return {
        "metadata": {"queryId": "q_1", "queryState": "FINISHED"},
        "context": {"serverVersion": "484"},
        "endTime": NOW.isoformat().replace("+00:00", "Z"),
        "ioMetadata": {"inputs": [_input()] if inputs is None else inputs},
    } | changes


_MATCH = ("lake_prod", VERSION, "prod", "main", "warehouse/orders")


@pytest.mark.parametrize("state", ["FINISHED", "FAILED"])
def test_a_query_counts_once_for_each_table_that_it_read(state) -> None:
    event = _event(
        [_input(table="z"), _input(), _input(connectorName=None), _input()],
        metadata={"queryId": "q" * 128, "queryState": state},
    )
    assert usage._completed_event(event, BINDINGS) == (
        "q" * 128,
        NOW,
        state,
        [_MATCH, (*_MATCH[:4], "warehouse/z")],
    )


@pytest.mark.parametrize(
    "unknown",
    [
        {"catalogVersion": "default"},
        {"catalogVersion": "1" * 64},
        {"catalogName": "other"},
        {"connectorName": "delta_lake"},
        # Names in a catalog that phlo does not know are not judged either.
        {"catalogName": "other", "table": "a/b"},
    ],
)
def test_an_input_of_another_catalog_is_left_out(unknown) -> None:
    event = _event([_input(**unknown), _input()])
    assert usage._completed_event(event, BINDINGS)[3] == [_MATCH]


@pytest.mark.parametrize(
    "event",
    [
        [],
        _event(metadata=None),
        _event(context=[]),
        _event(ioMetadata="x"),
        _event(metadata={"queryState": "FINISHED"}),
        _event(metadata={"queryId": "q-1", "queryState": "FINISHED"}),
        _event(metadata={"queryId": "q_1\n", "queryState": "FINISHED"}),
        _event(metadata={"queryId": "q" * 129, "queryState": "FINISHED"}),
        _event(metadata={"queryId": "q_1", "queryState": "RUNNING"}),
        _event(context={"serverVersion": "483"}),
        _event(endTime=None),
        _event(endTime="yesterday"),
        _event(endTime=NOW.replace(tzinfo=None).isoformat()),
        # Hours ahead, as NOW is read long before this test runs.
        _event(endTime=(NOW + timedelta(hours=6)).isoformat()),
        _event({}),
        _event([_input()] * 101),
        _event(["orders"]),
        _event([_input(table=None)]),
        _event([_input(schema=3)]),
        _event([_input(catalogName="Lake")]),
        _event([_input(catalogVersion="1" * 129)]),
        _event([_input(table="")]),
        _event([_input(schema="")]),
        _event([_input(schema="s" * 257)]),
        _event([_input(table="t" * 257)]),
        _event([_input(table="a/b")]),
        _event([_input(schema="a/b")]),
    ],
)
def test_an_event_that_trino_would_not_send_is_refused(event) -> None:
    with pytest.raises(ValueError):
        usage._completed_event(event, BINDINGS)


def test_an_event_at_every_limit_is_accepted() -> None:
    event = _event(
        [_input(schema="s" * 256, table="t" * 256)] * 100,
        endTime=(NOW + timedelta(minutes=4)).isoformat(),
    )
    [match] = usage._completed_event(event, BINDINGS)[3]
    assert match[4] == f"{'s' * 256}/{'t' * 256}"


# -- the endpoint --------------------------------------------------------------------------


@pytest.fixture
def report(monkeypatch: pytest.MonkeyPatch):
    app = FastAPI()
    app.include_router(usage.router)
    saved: list[tuple] = []
    caller = SimpleNamespace(
        principal=SimpleNamespace(principal_type="service", subject="listener")
    )
    monkeypatch.setattr(usage, "get_request_principal", lambda _request: caller.principal)
    monkeypatch.setattr(usage, "_save_event", lambda *event: saved.append(event) or len(event[4]))

    def report(body: Any = None, query: str = "source_id=cluster"):
        content = body if isinstance(body, bytes) else json.dumps(body or _real_event()).encode()
        return TestClient(app).post(f"/trino/query-completed?{query}", content=content)

    report.saved, report.caller = saved, caller
    return report


def _real_event() -> dict[str, Any]:
    version = usage.catalog_version("lake_prod", _properties("main"))
    return _event([_input(catalogVersion=version)])


def test_a_report_of_the_right_service_is_saved(report) -> None:
    answer = report()
    assert (answer.status_code, answer.json()) == (202, {"observed_inputs": 1})
    [(source, query, at, state, matches)] = report.saved
    assert (source, query, at, state) == ("cluster", "q_1", NOW, "FINISHED")
    assert [match[2:] for match in matches] == [("prod", "main", "warehouse/orders")]


@pytest.mark.parametrize(
    ("principal", "query", "status"),
    [
        (None, "source_id=cluster", 403),
        (("user", "listener"), "source_id=cluster", 403),
        (("service", "someone"), "source_id=cluster", 403),
        (("service", "listener"), "source_id=other", 403),
        (("service", "listener"), "", 422),
        (("service", "listener"), "source_id=cluster&source_id=cluster", 422),
    ],
)
def test_a_report_of_anyone_else_is_refused(report, principal, query, status) -> None:
    report.caller.principal = principal and SimpleNamespace(
        principal_type=principal[0], subject=principal[1]
    )
    assert report(query=query).status_code == status
    assert report.saved == []


@pytest.mark.parametrize("body", [b"{", b"\xff", b"[]", b"1"])
def test_a_report_that_is_no_event_is_refused(report, body) -> None:
    assert report(body).status_code == 422
    assert report.saved == []


def test_a_report_is_read_up_to_its_largest_size(report) -> None:
    body = json.dumps(_real_event()).encode()
    largest = body + b" " * (usage._MAX_BODY - len(body))
    assert report(largest).status_code == 202
    assert report(largest + b" ").status_code == 413
    assert len(report.saved) == 1


# -- storage ---------------------------------------------------------------------------------


class _Database:
    """Answers each statement with the next prepared rows and keeps what it was sent."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.sent: list[tuple[str, Any]] = []

    @contextmanager
    def cursor(self):
        yield self

    def execute(self, statement: str, values: Any = None) -> None:
        self.sent.append((" ".join(statement.split()), values))

    def fetchone(self) -> Any:
        return self.answers.pop(0)

    def fetchall(self) -> Any:
        return self.answers.pop(0)

    def inserted(self) -> list[Any]:
        return [values for text, values in self.sent if "INTO phlo.asset_query_usage" in text]


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch):
    def database(*answers: Any) -> _Database:
        fake = _Database(*answers)

        @contextmanager
        def transaction():
            yield fake

        monkeypatch.setattr(usage, "_transaction", transaction)
        return fake

    return database


def test_a_finished_query_is_stored_for_each_table_without_its_text(database) -> None:
    db = database(("q_1",))
    matches = [_MATCH, (*_MATCH[:4], "warehouse/z")]

    assert usage._save_event("cluster", "q_1", NOW, "FINISHED", matches) == 2

    assert db.inserted() == [
        ("cluster", "q_1", VERSION, "prod", "main", table, NOW)
        for table in ("warehouse/orders", "warehouse/z")
    ]
    # Everything older than 30 days goes in the same transaction.
    assert [text.split()[2] for text, _values in db.sent if text.startswith("DELETE")] == [
        "phlo.asset_query_usage",
        "phlo.query_usage_event",
    ]


@pytest.mark.parametrize(
    ("state", "at"), [("FAILED", NOW), ("FINISHED", NOW - timedelta(days=30, minutes=1))]
)
def test_a_failed_or_old_query_is_remembered_but_not_counted(database, state, at) -> None:
    db = database(("q_1",))
    assert usage._save_event("cluster", "q_1", at, state, [_MATCH]) == 0
    assert db.inserted() == []
    assert db.sent[0][1][:2] == ("cluster", "q_1")


def test_a_repeated_report_counts_once_and_a_changed_one_conflicts(database) -> None:
    first = database(("q_1",))
    usage._save_event("cluster", "q_1", NOW, "FINISHED", [_MATCH])
    digest = first.sent[0][1][2]

    same = database(None, (digest,))
    assert usage._save_event("cluster", "q_1", NOW, "FINISHED", [_MATCH]) == 0
    assert len(same.sent) == 2

    for at, state, matches in (
        (NOW + timedelta(seconds=1), "FINISHED", [_MATCH]),
        (NOW, "FAILED", [_MATCH]),
        (NOW, "FINISHED", []),
    ):
        changed = database(None, (digest,))
        with pytest.raises(HTTPException) as refused:
            usage._save_event("cluster", "q_1", at, state, matches)
        assert refused.value.status_code == 409
        assert changed.inserted() == []


def _rows(count: int) -> list[tuple]:
    return [(NOW - timedelta(minutes=n), f"q_{n}", "cluster", VERSION) for n in range(count)]


def _read(cursor: str | None = None, *, limit: int = 2, **changes: str) -> usage.QueryUsagePage:
    scope = {"env": "prod", "ref": "main", "asset_id": "orders", "table_id": "warehouse/orders"}
    return usage.read_query_usage(**(scope | changes), limit=limit, cursor=cursor)


def test_usage_is_read_in_pages_that_follow_each_other(database) -> None:
    first = database(_rows(3))
    page = _read()
    assert (page.status, page.reason, page.table_name) == ("partial", None, "warehouse.orders")
    assert [item.query_id for item in page.items] == ["q_0", "q_1"]
    assert first.sent[0][1] == ("prod", "main", "warehouse/orders", *(None,) * 5, 3)

    after = NOW - timedelta(minutes=1)
    second = database(_rows(3)[2:])
    last = _read(page.next_cursor)
    assert second.sent[0][1][3:] == (after, after, "q_1", "cluster", VERSION, 3)
    assert [item.query_id for item in last.items] == ["q_2"]
    assert last.next_cursor is None


def test_a_full_last_page_has_no_next_one(database) -> None:
    database(_rows(2))
    assert _read().next_cursor is None


def test_no_usage_says_that_there_is_no_evidence(database) -> None:
    database([])
    page = _read()
    assert (page.status, page.reason, page.items) == (
        "unavailable",
        "no_verified_query_evidence",
        [],
    )


def _encoded(value: Any) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


_KEY = ["prod", "main", "orders", "warehouse/orders", NOW.isoformat(), "q", "s", "v"]


@pytest.mark.parametrize(
    "cursor",
    [
        "x" * 1025,
        "a",
        "%%%%",
        _encoded({}),
        _encoded(_KEY[:7]),
        _encoded([*_KEY, "x"]),
        *(
            _encoded([*_KEY[:index], value, *_KEY[index + 1 :]])
            for index, value in (
                (0, "staging"),
                (1, "candidate"),
                (2, "customers"),
                (3, "warehouse/customers"),
                (4, "yesterday"),
                (4, 5),
                (4, NOW.replace(tzinfo=None).isoformat()),
                (5, ""),
                (6, None),
                (7, 1),
            )
        ),
    ],
)
def test_a_cursor_of_another_question_is_refused(database, cursor) -> None:
    db = database()
    with pytest.raises(HTTPException) as refused:
        _read(cursor)
    assert refused.value.status_code == 400
    assert db.sent == []


def test_the_cursor_that_the_refused_ones_were_made_from_is_right(database) -> None:
    database([])
    assert _read(_encoded(_KEY)).items == []


# -- the connection ----------------------------------------------------------------------------


def _settings(monkeypatch: pytest.MonkeyPatch, url: str | None) -> None:
    settings = SimpleNamespace(api_database_url=url)
    monkeypatch.setattr(usage, "get_core_process_settings", lambda: settings)


def test_without_a_database_usage_is_unavailable(monkeypatch) -> None:
    _settings(monkeypatch, None)
    unavailable = pytest.raises(BackendUnavailableError, match="storage is unavailable")
    with unavailable, usage._transaction():
        raise AssertionError("no connection was made")


@pytest.mark.parametrize(
    ("error", "raised", "committed"),
    [
        (None, None, True),
        (psycopg2.OperationalError("gone"), BackendUnavailableError, False),
        (HTTPException(status_code=409), HTTPException, False),
    ],
)
def test_a_transaction_is_kept_only_when_it_went_well(monkeypatch, error, raised, committed):
    calls: list[str] = []
    connection = SimpleNamespace(
        commit=lambda: calls.append("commit"), close=lambda: calls.append("close")
    )
    _settings(monkeypatch, "postgresql://db")
    monkeypatch.setattr(usage.psycopg2, "connect", lambda dsn: connection)

    def work() -> None:
        with usage._transaction() as opened:
            assert opened is connection
            if error:
                raise error

    if raised:
        with pytest.raises(raised):
            work()
    else:
        work()
    assert calls == (["commit"] if committed else []) + ["close"]
