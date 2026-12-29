"""Failed loads among the notifications: what counts as news, and for whom."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
import test_v1_run_activity as activity_api
from phlo.capabilities.alerts import AlertEvent

from phlo_api import activity, incidents, notifications
from phlo_api.errors import BackendUnavailableError

DOWN = activity_api.DOWN
lakehouse = activity_api.lakehouse
airflowish = activity_api.airflowish
client = activity_api.client
_starts_now = activity_api._each_test_starts_now


@pytest.fixture
def inbox(lakehouse, monkeypatch):
    http, house = lakehouse
    read: dict[str, Any] = {}
    someone = SimpleNamespace(
        subject="u-1", email="ana@example.com", principal_type="user", groups=()
    )
    monkeypatch.setattr(incidents, "get_request_principal", lambda _: someone)
    monkeypatch.setattr(notifications, "_notification_candidates", lambda *_: [])
    monkeypatch.setattr(notifications, "_read_until", lambda *_: read)
    monkeypatch.setattr(notifications.inbox, "kept", lambda _root: [])

    def show(more: str = "", view: str = "all") -> dict[str, Any]:
        activity.forget()
        return activity_api._get(http, f"notifications?view={view}{more}")

    return SimpleNamespace(show=show, house=house, read=read, someone=someone)


def _mark(inbox) -> None:
    """Read everything that is listed now."""
    for item in inbox.show()["items"]:
        found = notifications._NEWS_ID.fullmatch(item["id"])
        assert found is not None
        inbox.read[found[1]] = notifications._EPOCH + notifications.timedelta(
            microseconds=int(found[2])
        )


def _titles(page: dict[str, Any]) -> list[str]:
    return [item["reason"]["title"] for item in page["items"]]


def test_one_source_that_is_down_is_one_item(inbox) -> None:
    for number in range(3):
        inbox.house.ran(f"s{number}", f"shop_{number}", 30, failed=DOWN.format(number))
    page = inbox.show()
    [item] = page["items"]
    assert (item["type"], item["read"], page["unread"]) == ("failed_load", False, 1)
    assert item["reason"]["stopped_count"] == 3
    assert page["loads_known"] is True
    assert inbox.show(view="watching")["items"] == []


def test_failing_again_is_news_only_after_it_worked(inbox) -> None:
    house = inbox.house
    house.ran("first", "shop_0", 60, failed=DOWN.format("0"))
    _mark(inbox)
    assert inbox.show()["unread"] == 0

    house.ran("second", "shop_0", 50, failed=DOWN.format("0"))
    assert inbox.show()["unread"] == 0

    house.ran("good", "shop_0", 40)
    [item] = inbox.show()["items"]
    assert (item["read"], item["reason"]["recovered_count"]) == (True, 1)
    assert inbox.show("&unread_only=true")["items"] == []

    house.ran("third", "shop_0", 30, failed=DOWN.format("0"))
    [item] = inbox.show()["items"]
    assert item["read"] is False
    assert item["occurred_at"] > item["reason"]["first_failed_at"]


def test_a_job_that_builds_no_table_is_news_in_the_same_way(inbox) -> None:
    house = inbox.house
    house.ran("first", "", 60, failed="disk is full", assets=())
    [item] = inbox.show()["items"]
    assert [job["state"] for job in item["reason"]["jobs"]] == ["failed"]
    assert item["read"] is False
    _mark(inbox)
    house.ran("second", "", 50, failed="disk is full", assets=())
    assert inbox.show()["unread"] == 0
    house.ran("good", "", 40, assets=())
    house.ran("third", "", 30, failed="disk is full", assets=())
    assert inbox.show()["unread"] == 1


def test_what_the_project_no_longer_has_is_left_out(inbox) -> None:
    inbox.house.ran("old", "renamed", 30, failed=DOWN.format("0"))
    assert inbox.show()["items"] == []


def test_for_you_is_what_you_own_what_nobody_owns_or_your_domains(inbox) -> None:
    house = inbox.house
    listed = house.list_assets

    async def owned() -> list[Any]:
        owners = {"shop_0": "Ana@example.com", "shop_1": "Finance", "shop_2": "bo@example.com"}
        return [
            replace(asset, metadata={**asset.metadata, "owner": owners[asset.key[0]]})
            if asset.key[0] in owners
            else asset
            for asset in await listed()
        ]

    house.model.list_assets = owned
    for number, column in enumerate(("mine", "group", "other")):
        house.ran(f"r{number}", f"shop_{number}", 30 - number, failed=f"column {column} is missing")
    house.ran("free", "finance_0", 10, failed="column nobody is missing")
    title = "The column {} is missing".format

    assert _titles(inbox.show(view="for_you")) == [title("nobody"), title("mine")]
    inbox.someone.groups = ("finance",)
    assert _titles(inbox.show(view="for_you")) == [title("nobody"), title("group"), title("mine")]
    inbox.someone.groups = ()
    # Someone who chose domains hears of those, and of their own tables.
    assert _titles(inbox.show("&domain=Shop", "for_you")) == [
        title("other"),
        title("group"),
        title("mine"),
    ]
    # A domain that is gone is no choice.
    assert _titles(inbox.show("&domain=gone", "for_you")) == [title("nobody"), title("mine")]
    assert len(inbox.show()["items"]) == 4
    # Who owns nothing and chose nothing hears of everything.
    inbox.someone.email = "new@example.com"
    assert len(inbox.show(view="for_you")["items"]) == 4


@pytest.fixture
def raised(inbox, monkeypatch):
    """Raise alerts, each a minute after the one before."""
    events: list[AlertEvent] = []
    monkeypatch.setattr(notifications.inbox, "kept", lambda _root: events)

    def alert(kind: Any, title: str, **more: Any) -> None:
        at = datetime.now(UTC) - timedelta(minutes=60 - len(events))
        event = AlertEvent(
            kind=kind, key=title, title=title, occurred_at=at, **{"message": "", **more}
        )
        events.append(event)

    return alert


def test_the_same_alert_again_is_one_item_and_news_again(inbox, raised) -> None:
    raised("load_unusual", "Unusual load: shop_0", subject="shop_0")
    raised("backup_failed", "Backup failed")
    raised("load_unusual", "Unusual load: shop_0", subject="shop_0")
    page = inbox.show()
    assert [(item["kind"], item["times"], item["asset_id"]) for item in page["items"]] == [
        ("load_unusual", 2, "shop_0"),
        ("backup_failed", 1, None),
    ]
    _mark(inbox)
    assert inbox.show()["unread"] == 0
    raised("backup_failed", "Backup failed")
    assert [item["read"] for item in inbox.show()["items"]] == [False, True]


def test_the_run_of_an_alert_is_a_link_and_not_a_line(inbox, raised) -> None:
    inbox.house.ran("abc", "shop_0", 30)
    message = "It loaded 1 row. It usually loads 20.\nRun id: abc. See it with: phlo logs --run abc"
    raised("load_unusual", "Unusual load: shop_0", subject="shop_0", run_id="abc", message=message)
    (item,) = inbox.show()["items"]
    assert item["message"] == "It loaded 1 row. It usually loads 20."
    assert item["run_id"] == "abc"


def test_an_alert_is_over_once_phlo_says_that_all_is_well(inbox, raised) -> None:
    about = {"details": {"incident_key": "service:trino"}}
    raised("service_recovered", "Service recovered: trino", **about)
    assert inbox.show()["items"] == []
    raised("service_unhealthy", "Service unhealthy: trino", **about)
    [item] = inbox.show()["items"]
    assert (item["read"], item["over_at"]) == (False, None)
    raised("service_recovered", "Service recovered: trino", **about)
    [item] = inbox.show()["items"]
    assert item["title"] == "Service unhealthy: trino"
    assert item["read"] and item["over_at"] > item["occurred_at"]
    raised("service_unhealthy", "Service unhealthy: trino", **about)
    [item] = inbox.show()["items"]
    assert (item["read"], item["over_at"], item["times"]) == (False, None, 2)


def test_a_failed_run_is_told_of_once(inbox, raised, monkeypatch) -> None:
    inbox.house.ran("r1", "shop_0", 30, failed=DOWN.format("0"))
    raised("run_failed", "Run failed: shop_0", run_id="r1")
    # It did not pass in the same run, and is something else to look at.
    raised("check_failed", "Quality check failed: shop_1 / rows", run_id="r1", subject="shop_1")
    raised("run_failed", "Source did not answer: shop_2", subject="shop_2")
    assert [item["type"] for item in inbox.show()["items"]].count("alert") == 2
    # Of a run that is nowhere to be found, only another environment can know more.
    monkeypatch.setattr(notifications, "_targets", lambda: {"prod": 1})
    raised("run_failed", "Run failed: elsewhere", run_id="other")
    assert len(inbox.show()["items"]) == 4
    monkeypatch.setattr(notifications, "_targets", lambda: {"prod": 1, "staging": 2})
    assert len(inbox.show()["items"]) == 3


def test_an_alert_about_a_table_of_someone_else_is_not_for_you(inbox, raised) -> None:
    listed = inbox.house.list_assets

    async def owned() -> list[Any]:
        owners = {"shop_0": "ana@example.com", "shop_1": "bo@example.com"}
        return [
            replace(asset, metadata={**asset.metadata, "owner": owners[asset.key[0]]})
            if asset.key[0] in owners
            else asset
            for asset in await listed()
        ]

    inbox.house.model.list_assets = owned
    for subject in ("shop_0", "shop_1", "finance_0", None):
        raised("check_failed", f"About {subject}", subject=subject)
    for_you = inbox.show(view="for_you")["items"]
    assert {item["title"] for item in for_you} == {"About shop_0", "About finance_0", "About None"}
    assert len(inbox.show()["items"]) == 4


def test_what_someone_turned_off_is_no_news_until_it_is_on_again(
    inbox, raised, tmp_path, monkeypatch
) -> None:
    inbox.house.ran("r1", "shop_0", 30, failed=DOWN.format("0"))
    raised("check_failed", "Late: shop_1", subject="shop_1")
    raised("load_unusual", "Unusual load: shop_2", subject="shop_2")
    assert inbox.show()["unread"] == 3
    files = [tmp_path / f"descriptions/shop_{number}.yml" for number in (0, 1)]
    files[0].parent.mkdir()
    for file in files:
        file.write_text(f"table: {file.stem}\nturned_off: true\n")
    [item] = inbox.show()["items"]
    assert item["title"] == "Unusual load: shop_2"

    # The project's files still say so while the orchestrator cannot be asked.
    async def away(*_: Any) -> None:
        raise BackendUnavailableError("The orchestrator is away.")

    with monkeypatch.context() as patched:
        patched.setattr(notifications, "read_scene", away)
        assert [item["title"] for item in inbox.show()["items"]] == ["Unusual load: shop_2"]
    for file in files:
        file.unlink()
    assert inbox.show()["unread"] == 3


def test_incidents_still_show_when_the_runs_cannot_be_read(inbox, raised, monkeypatch) -> None:
    async def away(*_: Any) -> None:
        raise BackendUnavailableError("The orchestrator is away.")

    monkeypatch.setattr(notifications, "read_scene", away)
    page = inbox.show()
    assert (page["items"], page["loads_known"]) == ([], False)
    raised("run_failed", "Run failed: shop_0", run_id="r1")
    assert [item["type"] for item in inbox.show()["items"]] == ["alert"]


def test_nothing_is_read_for_someone_who_is_not_signed_in(inbox, monkeypatch) -> None:
    monkeypatch.setattr(incidents, "get_request_principal", lambda _: None)

    async def never(*_: Any) -> None:
        pytest.fail("runs were read before the caller was known")

    monkeypatch.setattr(notifications, "read_scene", never)
    with pytest.raises(notifications.HTTPException) as refused:
        asyncio.run(notifications.v1_notifications(SimpleNamespace(), "prod"))
    assert refused.value.status_code == 401
