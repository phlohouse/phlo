"""Failed loads among the notifications: what counts as news, and for whom."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
import test_v1_run_activity as activity_api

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

    def show(more: str = "", view: str = "all") -> dict[str, Any]:
        activity.forget()
        return activity_api._get(http, f"notifications?view={view}{more}")

    return SimpleNamespace(show=show, house=house, read=read, someone=someone)


def _mark(inbox) -> None:
    """Read everything that is listed now."""
    for item in inbox.show()["items"]:
        found = notifications._LOAD_ID.fullmatch(item["id"])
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


def test_for_you_is_what_you_own_what_nobody_owns_or_your_teams(inbox) -> None:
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
    # Someone who chose teams hears of those, and of their own tables.
    assert _titles(inbox.show("&team=bo@example.com", "for_you")) == [title("other"), title("mine")]
    # A team that is gone is no choice.
    assert _titles(inbox.show("&team=gone", "for_you")) == [title("nobody"), title("mine")]
    assert len(inbox.show()["items"]) == 4
    # Who owns nothing and chose nothing hears of everything.
    inbox.someone.email = "new@example.com"
    assert len(inbox.show(view="for_you")["items"]) == 4


def test_incidents_still_show_when_the_runs_cannot_be_read(inbox, monkeypatch) -> None:
    async def away(*_: Any) -> None:
        raise BackendUnavailableError("The orchestrator is away.")

    monkeypatch.setattr(notifications, "read_scene", away)
    page = inbox.show()
    assert (page["items"], page["loads_known"]) == ([], False)


def test_nothing_is_read_for_someone_who_is_not_signed_in(inbox, monkeypatch) -> None:
    monkeypatch.setattr(incidents, "get_request_principal", lambda _: None)

    async def never(*_: Any) -> None:
        pytest.fail("runs were read before the caller was known")

    monkeypatch.setattr(notifications, "read_scene", never)
    with pytest.raises(notifications.HTTPException) as refused:
        asyncio.run(notifications.v1_notifications(SimpleNamespace(), "prod"))
    assert refused.value.status_code == 401
