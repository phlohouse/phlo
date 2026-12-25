"""SQL that shows and changes the settings, as the Query page and notebooks run it."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from phlo.capabilities import AuthResult
from phlo.rbac.statements import StatementInvalid

from phlo_api import own_sql, settings_sql
from phlo_api.errors import ConflictError, ForbiddenError
from phlo_api.sql_access import QueryDeniedError

_FILES = [{"path": "phlo.yaml", "before": "name: shop\n", "after": "name: shop\ntimezone: x\n"}]


@pytest.fixture
def host(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """A host that says what each look sees, and keeps what it is asked to do."""
    listed = {"name": "timezone", "value": "UTC", "default": "UTC", "title": "Time zone"}
    switch = {"name": "wap.enabled", "value": True, "default": False, "title": "Check first"}
    state = SimpleNamespace(
        asked=[],
        looked=[],
        plan={"starts": [], "restarts": [], "stops": [], "files": _FILES},
        looks_well=True,
        done=SimpleNamespace(state="done", said=None),
        waited=False,
    )

    def look(_root, kind, details, _by):
        state.looked.append((kind, details))
        if len(state.looked) == 1:
            return None, True
        if not state.looks_well:
            return SimpleNamespace(state="failed", said="there is no setting called x"), False
        shown: Any = {"settings": [listed, switch]} if kind == "settings.look" else state.plan
        return SimpleNamespace(state="done", said=None, result=shown), False

    async def ask(_auth, kind, details):
        state.asked.append((kind, details))
        return {"id": "1"}

    async def finished(_job_id, **_words):
        state.waited = True
        return state.done

    async def there() -> None:
        return None

    monkeypatch.setattr(settings_sql, "project_root", lambda: tmp_path)
    monkeypatch.setattr(settings_sql.store, "look", look)
    monkeypatch.setattr(settings_sql, "ask_host", ask)
    monkeypatch.setattr(settings_sql, "finished_on_host", finished)
    monkeypatch.setattr(settings_sql, "require_helper", there)
    monkeypatch.setattr(settings_sql, "token_withholds", lambda *_a: False)
    return state


def _access(admin: bool = True) -> Any:
    return SimpleNamespace(may_give_access=lambda: admin, said_role=lambda: "")


def _run(sql: str, *, admin: bool = True) -> settings_sql.SettingsWork:
    request: Any = None
    actor: Any = SimpleNamespace(subject="anna")
    work = own_sql.plan_own_sql(request, actor, sql, _access(admin))
    assert isinstance(work, settings_sql.SettingsWork)
    asyncio.run(own_sql.run_own_sql(work))
    return work


def test_show_settings_lists_what_the_host_sees(host) -> None:
    work = _run("SHOW SETTINGS;")
    assert (work.changes, work.view) == (False, None)
    assert [row["value"] for row in work.rows["rows"]] == ["UTC", "true"]
    assert host.asked == []


def test_a_change_goes_through_the_settings_command(host) -> None:
    host.plan["restarts"] = ["dagster", "dagster-daemon"]
    work = _run("ALTER LAKEHOUSE SET timezone = 'Europe/London', wap.enabled = ON")
    changes = ['timezone="Europe/London"', "wap.enabled=true"]
    assert host.asked == [("settings.set", {"changes": changes})]
    assert host.waited and work.view is not None
    assert work.view.did == [
        "timezone is Europe/London.",
        "wap.enabled is true.",
        "Restarted dagster and dagster-daemon.",
    ]
    assert [file.path for file in work.view.files] == ["phlo.yaml"]


def test_it_answers_before_a_change_that_restarts_the_api(host) -> None:
    host.plan["restarts"] = ["dagster", "phlo-api"]
    work = _run("ALTER LAKEHOUSE UNSET timezone")
    assert host.asked == [("settings.set", {"changes": ["timezone="]})]
    assert not host.waited
    assert "phlo saves this now" in work.did[0]
    assert "dagster and phlo-api start again" in work.notes[0]


def test_what_is_so_already_asks_for_nothing(host) -> None:
    host.plan["files"] = []
    assert "Nothing changed" in _run("ALTER LAKEHOUSE SET timezone = 'UTC'").did[0]
    assert host.asked == []


def test_the_host_can_refuse(host) -> None:
    host.done = SimpleNamespace(state="failed", said="dagster did not start")
    with pytest.raises(ConflictError, match="dagster did not start"):
        _run("ALTER LAKEHOUSE SET wap.enabled = TRUE")
    host.looks_well = False
    with pytest.raises(ConflictError, match="no setting called x"):
        _run("ALTER LAKEHOUSE SET x.y = 1")


@pytest.mark.parametrize(
    ("sql", "said"),
    [
        ("SHOW SETTINGS; ALTER LAKEHOUSE SET a = 1", "by itself"),
        ("ALTER LAKEHOUSE SET a = 1; ALTER LAKEHOUSE UNSET a", "there twice"),
    ],
)
def test_statements_that_do_not_go_together(host, sql: str, said: str) -> None:
    with pytest.raises(StatementInvalid, match=said):
        _run(sql)


def test_the_second_factor_is_needed_to_stop_asking_for_it(host, monkeypatch) -> None:
    nobody = AuthResult(authenticated=False, reason_code="no_session")
    monkeypatch.setattr("phlo_api.second_factor.needs_second_factor", lambda: True)
    monkeypatch.setattr("phlo_api.second_factor.authenticate_request", lambda _request: nobody)
    with pytest.raises(ForbiddenError, match="second factor"):
        _run("ALTER LAKEHOUSE SET api.second_factor = false")
    assert not host.asked


def test_only_an_administrator_sees_or_changes_settings(host) -> None:
    for sql in ("SHOW SETTINGS", "ALTER LAKEHOUSE SET timezone = 'UTC'"):
        with pytest.raises(QueryDeniedError, match="administrator"):
            _run(sql, admin=False)
    assert host.looked == host.asked == []
