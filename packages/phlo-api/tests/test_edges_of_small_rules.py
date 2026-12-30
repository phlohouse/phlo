"""The exact edges of small rules, where one wrong sign would go unseen."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import HTTPException

from phlo_api import access_sql, branch_schema_resolution, incidents
from phlo_api.actions import commands
from phlo_api.api import v1_assets
from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    ConflictError,
    UnprocessableInputError,
)
from phlo_api.observatory_api import observatory_services

if TYPE_CHECKING:
    from phlo.exceptions import PhloError

KEY = ["gold", "orders"]


def _export(names: list[str], **changed: Any) -> dict[str, Any]:
    payload = {
        "version": 1,
        "asset_key": KEY,
        "complete": True,
        "checks": [{"name": name, "description": None} for name in names],
        **changed,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    payload["digest"] = hashlib.sha256(canonical).hexdigest()
    entry = {"label": v1_assets._CHECK_INVENTORY_METADATA_KEY, "jsonString": json.dumps(payload)}
    return {"assetKey": {"path": KEY}, "metadataEntries": [entry]}


def _checks(node: dict[str, Any]) -> list[str]:
    return [check.name for check in v1_assets._local_check_export(node, KEY) or []]


def test_a_list_of_checks_is_taken_as_dagster_wrote_it() -> None:
    assert _checks(_export(["a", "b"])) == ["a", "b"]
    assert _checks(_export([])) == []
    most = [f"check_{number:03}" for number in range(v1_assets._CHECK_DEFINITION_LIMIT)]
    assert _checks(_export(most)) == most


@pytest.mark.parametrize("node", [{}, {"metadataEntries": []}, {"metadataEntries": [{}, "x"]}])
def test_an_asset_without_a_list_of_checks_says_so(node: dict[str, Any]) -> None:
    assert v1_assets._local_check_export(node, KEY) is None


@pytest.mark.parametrize(
    ("node", "error"),
    [
        (_export(["b", "a"]), BadGatewayError),
        (_export(["a", "a"]), BadGatewayError),
        (_export(["a"], version=2), BadGatewayError),
        (_export(["a"], version=True), BadGatewayError),
        (_export(["a"], asset_key=["gold", "other"]), BadGatewayError),
        (_export(["a"], complete="yes"), BadGatewayError),
        (_export(["a"], checks={}), BadGatewayError),
        (_export(["a"], complete=False), BackendUnavailableError),
        (_export([f"check_{number:03}" for number in range(101)]), BackendUnavailableError),
        ({"metadataEntries": {}}, BadGatewayError),
        ({"metadataEntries": _export([])["metadataEntries"] * 2}, BadGatewayError),
    ],
)
def test_a_wrong_list_of_checks_is_refused(node: dict[str, Any], error: type[PhloError]) -> None:
    with pytest.raises(error):
        v1_assets._local_check_export(node, KEY)


def test_a_changed_list_of_checks_is_noticed() -> None:
    node = _export(["a", "b"])
    entry = node["metadataEntries"][0]
    entry["jsonString"] = entry["jsonString"].replace('"a"', '"c"')
    with pytest.raises(BadGatewayError):
        v1_assets._local_check_export(node, KEY)


def test_the_command_whose_name_fits_comes_before_one_that_only_mentions_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    known = [
        {"command": "phlo status", "does": "Shows runs. A backup shows too."},
        {"command": "phlo backup create", "does": "Copies the lakehouse."},
        {"command": "phlo backup list", "does": "Every backup."},
        {"command": "phlo deploy", "does": "Sends the project to a server."},
    ]

    async def all_commands() -> list[dict[str, Any]]:
        return known

    monkeypatch.setattr(commands, "all_commands", all_commands)

    def found(words: str) -> list[str]:
        return [one["command"] for one in asyncio.run(commands.commands_for(words))]

    assert found("Backup") == ["phlo backup create", "phlo backup list", "phlo status"]
    assert found("backup list")[0] == "phlo backup list"
    # One letter says nothing, and neither does the name of phlo itself.
    assert found("a") == found("zebra") == []
    known += [{"command": f"phlo run {number}", "does": "Runs."} for number in range(9)]
    assert len(found("run")) == 8


def _cursor(**changed: Any) -> str:
    payload = {
        "env": "prod",
        "kind": "incidents",
        "at": datetime(2026, 1, 1, tzinfo=UTC).isoformat(),
        "id": "one",
        **changed,
    }
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")


def test_a_cursor_leads_back_to_its_place() -> None:
    place = (datetime(2026, 1, 1, tzinfo=UTC), "one")
    assert incidents._decode_cursor(_cursor(), "prod", "incidents") == place
    assert incidents._decode_cursor(None, "prod", "incidents") is None


@pytest.mark.parametrize(
    "changed",
    [
        {"env": "dev"},
        {"kind": "policies"},
        {"at": "2026-01-01T00:00:00"},
        {"at": "soon"},
        {"id": ""},
        {"id": 7},
        {"id": None},
        {"id": "x" * 1024},
    ],
)
def test_a_cursor_of_something_else_is_refused(changed: dict[str, Any]) -> None:
    with pytest.raises(HTTPException) as refused:
        incidents._decode_cursor(_cursor(**changed), "prod", "incidents")
    assert refused.value.status_code == 400


@pytest.mark.parametrize("answer", [{}, {"hash": ""}, {"hash": 5}, {"name": "other"}])
def test_a_temporary_branch_that_nessie_did_not_make_is_not_used(answer: dict[str, Any]) -> None:
    async def nessie(_method: str, _path: str, *, params: Any, body: Any) -> dict[str, Any]:
        assert body == {"type": "BRANCH", "name": "main", "hash": "aa"}
        made = {"type": "BRANCH", "name": params["name"], "hash": "bb"}
        if "hash" not in answer and "name" not in answer:
            del made["hash"]
        return {"reference": {**made, **answer}}

    with pytest.raises(ConflictError):
        asyncio.run(
            branch_schema_resolution._create_temporary_ref(
                ref="main", ref_hash="aa", nessie_request=nessie
            )
        )


@pytest.mark.parametrize("key", ["", "gold.", ".orders", "gold..orders"])
def test_a_key_with_an_empty_part_is_refused(key: str) -> None:
    assert branch_schema_resolution._key_parts("gold.orders") == ("gold", "orders")
    with pytest.raises(UnprocessableInputError):
        branch_schema_resolution._key_parts(key)


@pytest.mark.parametrize(
    ("code", "said", "host"),
    [
        (0, "unix:///run/docker.sock\n", "unix:///run/docker.sock"),
        (1, "unix:///x", None),
        (0, " \n", None),
    ],
)
def test_the_docker_context_counts_only_when_docker_names_one(
    monkeypatch: pytest.MonkeyPatch, code: int, said: str, host: str | None
) -> None:
    ask = observatory_services._docker_context_host
    ask.cache_clear()
    monkeypatch.setattr(
        observatory_services.subprocess,
        "run",
        lambda *_, **__: SimpleNamespace(returncode=code, stdout=said),
    )
    try:
        if host is None:
            with pytest.raises(observatory_services._NoDockerContextError):
                ask("docker", None, None, None)
        else:
            assert ask("docker", None, None, None) == host
    finally:
        ask.cache_clear()


@pytest.mark.parametrize(
    ("state", "audited"),
    [
        ("done", ["started", "done"]),
        ("failed", ["started", "failed"]),
        (None, ["started", "failed"]),
    ],
)
def test_a_change_of_access_is_written_down_before_and_after(
    monkeypatch: pytest.MonkeyPatch, state: str | None, audited: list[str]
) -> None:
    written: list[str] = []
    refreshed: list[bool] = []

    async def ask_host(_auth: Any, action: str, details: Any, *, seal: bool) -> dict[str, str]:
        assert (action, details, seal) == (
            "access.change",
            {"sql": "GRANT", "by": "ana", "why": "Asked."},
            False,
        )
        return {"id": "job"}

    async def finished(_job: str, **_: Any) -> SimpleNamespace:
        if state is None:
            raise TimeoutError
        return SimpleNamespace(state=state, said=None)

    monkeypatch.setattr(access_sql, "_sign", lambda _: None)
    monkeypatch.setattr(access_sql, "_audit", lambda _, outcome: written.append(outcome))
    monkeypatch.setattr(access_sql, "ask_host", ask_host)
    monkeypatch.setattr(access_sql, "finished_on_host", finished)
    backend = SimpleNamespace(refresh=lambda: refreshed.append(True))
    monkeypatch.setattr(access_sql, "project_backend", lambda: backend)
    plan: Any = SimpleNamespace(files={"access.yaml": ""}, did=[])
    work = access_sql.AccessWork("GRANT", "ana", "Asked.", plan=plan)
    if state == "done":
        asyncio.run(access_sql.make_access_change(work))
    else:
        with pytest.raises(TimeoutError if state is None else ConflictError):
            asyncio.run(access_sql.make_access_change(work))
    assert written == audited
    assert refreshed == ([] if state is None else [True])
    written.clear()
    asyncio.run(access_sql.make_access_change(access_sql.AccessWork("SHOW GRANTS", "ana")))
    assert written == []


def _backfill(
    days: dict[str, int], *, size: int = 3, stopped: int | None = None, now: int = 60
) -> Any:
    """A backfill of 1 to 3 January whose runs began so many minutes after midnight."""
    from phlo_api import backfills

    midnight = datetime(2026, 1, 10, tzinfo=UTC)

    def at(minutes: int) -> datetime:
        return midnight + timedelta(minutes=minutes)

    runs: Any = [
        SimpleNamespace(
            run=SimpleNamespace(created_at=at(minutes), job_id="load", run_id=day, state="success"),
            tables=(),
            record=None,
            partition=day,
            state="worked",
            moment=at(minutes),
        )
        for day, minutes in days.items()
    ]
    whole: Any = SimpleNamespace(
        id="b", size=size, first="2026-01-01", last="2026-01-03", started_at=None
    )
    note: Any = SimpleNamespace(stopped_at=None if stopped is None else at(stopped))
    return backfills.Entry(runs, whole, at(now), note)


def test_a_backfill_lists_the_days_that_have_no_run_yet(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo_api import backfills

    monkeypatch.setattr(backfills, "load_of", lambda *_: "worked")
    entry = _backfill({"2026-01-02": 0})
    assert [(part.partition, part.state) for part in entry.parts] == [
        ("2026-01-01", "waiting"),
        ("2026-01-02", "worked"),
        ("2026-01-03", "waiting"),
    ]
    assert (entry.total, entry.unstarted) == (3, 2)
    # Which days are missing is not known when they are not every day from first to last.
    some = _backfill({"2026-01-02": 0}, size=2)
    assert ([part.partition for part in some.parts], some.unstarted) == (["2026-01-02"], 1)


def test_a_backfill_is_given_up_when_nothing_starts_its_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from phlo_api import backfills

    monkeypatch.setattr(backfills, "load_of", lambda *_: "worked")
    between = int(backfills._BETWEEN_RUNS.total_seconds() // 60)
    to_stop = int(backfills._TO_STOP.total_seconds() // 60) or 1
    day = {"2026-01-01": 0}
    assert not _backfill(day, now=between).given_up
    assert _backfill(day, now=between + 1).given_up
    assert _backfill(day, now=0, stopped=0).given_up
    regardless = _backfill({**day, "2026-01-02": to_stop + 1}, now=to_stop + 1, stopped=0)
    assert regardless.goes_on_regardless and not regardless.given_up
    just_begun = _backfill({**day, "2026-01-02": 0}, now=1, stopped=0)
    assert not just_begun.goes_on_regardless and just_begun.given_up
    assert _backfill(day, now=0).goes_on_regardless is False
    every = {f"2026-01-0{number}": 0 for number in (1, 2, 3)}
    assert not _backfill(every, now=between * 9, stopped=0).given_up
