"""Issues about problems and wishes, in a tracker that a package brings."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import test_problems_postgres as problems
from phlo.capabilities.issue_trackers import (
    IssuePlace,
    IssueSetup,
    IssueTrackerError,
    MadeIssue,
)

from phlo_api.problems import issues

pytestmark = pytest.mark.integration
DOWN = problems.DOWN
postgres = problems.postgres
lakehouse = problems.lakehouse
airflowish = problems.airflowish
client = problems.client
shop = problems.shop
_starts_now = problems._starts_now


@dataclass
class Tracker:
    """Keeps what it is asked to make, and answers what the test says."""

    title: str = "Shop tickets"
    readers: str = "Anyone in the shop can read it."
    missing: IssueSetup | None = None
    refuses: str | None = None
    made: list[tuple[str, str, str]] = field(default_factory=list)
    closed: list[tuple[str, str, str]] = field(default_factory=list)

    def setup(self, root: Path) -> IssueSetup | None:
        return self.missing

    def places(self, root: Path) -> list[IssuePlace]:
        return [IssuePlace("till", "The till"), IssuePlace("shed", "The shed")]

    def create(self, root: Path, place: str, title: str, text: str) -> MadeIssue:
        if self.refuses:
            raise IssueTrackerError(self.refuses)
        self.made.append((place, title, text))
        return MadeIssue(f"T-{len(self.made)}", f"https://tickets.example.com/{len(self.made)}")

    def close(self, root: Path, place: str, label: str, why: str) -> bool:
        if self.refuses:
            raise IssueTrackerError(self.refuses)
        self.closed.append((place, label, why))
        return True


@pytest.fixture
def tracker(monkeypatch) -> Tracker:
    found = Tracker()
    monkeypatch.setattr(issues, "trackers", lambda: {"tickets": found})
    return found


def _post(shop: Any, path: str, body: Any, *, key: str = "once", status: int = 201) -> Any:
    answer = shop.http.post(f"/api/v1/{path}?env=prod", json=body, headers={"Idempotency-Key": key})
    assert answer.status_code == status, answer.text
    return answer.json()


def _get(shop: Any, path: str) -> Any:
    return problems.activity_api._get(shop.http, path)


ISSUE = {"tracker": "tickets", "place": "till", "title": " It is  down ", "text": "- Look"}


def test_a_problem_gets_one_issue_that_everyone_sees(shop, tracker) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()
    path = f"problems/{problem['id']}/issue"
    issue = {"tracker": "Shop tickets", "label": "T-1", "url": "https://tickets.example.com/1"}

    assert _post(shop, path, ISSUE)["issue"] == issue
    # Sent twice, as when a connection breaks, it is still one issue.
    assert _post(shop, path, ISSUE)["issue"] == issue
    assert tracker.made == [("till", "It is down", "- Look")]

    shop.subject = "ben"
    assert "T-1" in _post(shop, path, ISSUE, key="another", status=409)["error"]["message"]
    [seen] = shop.listed()
    assert seen["issue"] == issue


def test_a_problem_that_is_over_gets_no_issue(shop, tracker) -> None:
    report = shop.ask("", {"asset_id": "shop_0", "title": "Wrong"}, status=201)
    shop.ask(f"/{report['id']}/solve")
    _post(shop, f"problems/{report['id']}/issue", ISSUE, status=409)
    assert tracker.made == []


def test_an_issue_that_was_not_made_can_be_tried_again(shop, tracker) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()
    path = f"problems/{problem['id']}/issue"

    tracker.refuses = "The till is closed."
    assert _post(shop, path, ISSUE, status=502)["error"]["message"] == "The till is closed."
    assert shop.one(problem["id"])["issue"] is None
    tracker.refuses = None
    assert _post(shop, path, ISSUE)["issue"]["label"] == "T-1"


def test_the_draft_says_what_is_wrong_and_what_it_gives_away(shop, tracker) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    shop.house.ran("s1", "shop_1", 29, failed=DOWN.format("1"))
    shop.checked("c1", "finance_0", 20, 12)
    by_kind = {one["kind"]: one["id"] for one in shop.listed()}

    load = _get(shop, f"problems/{by_kind['load']}/issue")
    assert load["title"] == "shop-db did not answer"
    assert load["text"].startswith("2 tables could not be loaded since ")
    assert load["text"].endswith("Tables\n- `shop_0`\n- `shop_1`")
    assert load["holds"] == "It holds the error and the names of tables."

    check = _get(shop, f"problems/{by_kind['check']}/issue")
    assert "The check `has_an_order` of the table `finance_0` finds 12 rows" in check["text"]
    assert "no rows" in check["holds"]


def test_a_wish_names_its_table(shop, tracker) -> None:
    wish = {**ISSUE, "title": "Refunds by reason", "text": "For January.", "asset_id": "shop_0"}
    made = _post(shop, "issues", wish)
    assert made == _post(shop, "issues", wish)
    assert made["label"] == "T-1"
    assert tracker.made == [
        ("till", "Refunds by reason", "For January.\n\nAbout the table `shop_0` in phlo.")
    ]
    _post(shop, "issues", {**wish, "asset_id": "nowhere"}, key="b", status=404)
    _post(shop, "issues", {**wish, "title": "  "}, key="c", status=422)


def test_a_tracker_says_what_it_still_needs(shop, tracker) -> None:
    assert _get(shop, "issue-trackers/tickets/places")["items"] == [
        {"id": "till", "label": "The till"},
        {"id": "shed", "label": "The shed"},
    ]
    [ready] = _get(shop, "issue-trackers")["items"]
    assert (ready["title"], ready["needs"]) == ("Shop tickets", None)

    tracker.missing = IssueSetup("It needs a key.", ("TILL_KEY",))
    [waits] = _get(shop, "issue-trackers")["items"]
    assert (waits["needs"], waits["missing_secrets"]) == ("It needs a key.", ["TILL_KEY"])
    wish = {**ISSUE, "asset_id": "shop_0"}
    assert _post(shop, "issues", wish, status=409)["error"]["message"] == "It needs a key."


def test_without_a_package_there_is_nowhere_to_go(shop, monkeypatch) -> None:
    monkeypatch.setattr(issues, "trackers", dict)
    assert _get(shop, "issue-trackers")["items"] == []
    _post(shop, "issues", {**ISSUE, "asset_id": "shop_0"}, status=404)
