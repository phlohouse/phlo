"""Making issues in Jira, against a stand-in for its API."""

from __future__ import annotations

from pathlib import Path

import pytest
from phlo.capabilities.issue_trackers import IssueTracker, IssueTrackerError

from phlo_jira.plugin import JiraProvider
from phlo_jira.tracker import Jira, wiki_text


def test_the_plugin_offers_the_tracker() -> None:
    (spec,) = JiraProvider().get_issue_trackers()

    assert spec.name == "jira"
    assert isinstance(spec.provider, IssueTracker)


@pytest.mark.parametrize("email", ["ann@example.com", ""])
def test_an_issue_goes_to_the_project_that_was_chosen(
    jira, tmp_path: Path, monkeypatch, email: str
) -> None:
    """Jira Cloud takes the account with its token, and Jira Data Center the token alone."""
    monkeypatch.setenv("JIRA_EMAIL", email)
    made = Jira().create(tmp_path, "DATA", "Orders are\nwrong " + "x" * 300, "- one")

    assert (made.label, made.url) == ("DATA-17", f"{jira.url}/browse/DATA-17")
    (issue,) = jira.issues
    assert issue["project"] == {"key": "DATA"}
    assert issue["issuetype"] == {"name": "Task"}
    assert issue["summary"].startswith("Orders are wrong x")
    assert len(issue["summary"]) == 255
    assert issue["description"] == "* one"


def test_places_are_the_projects_that_the_account_sees(jira, tmp_path: Path, monkeypatch) -> None:
    assert [(place.id, place.label) for place in Jira().places(tmp_path)] == [
        ("DATA", "Shop data (DATA)"),
        ("WEB", "Website (WEB)"),
    ]

    monkeypatch.setenv("JIRA_PROJECTS", "WEB")
    assert [place.id for place in Jira().places(tmp_path)] == ["WEB"]
    with pytest.raises(IssueTrackerError, match="DATA isn't one of"):
        Jira().create(tmp_path, "DATA", "Title", "Text")


def test_markdown_becomes_jiras_own_marks() -> None:
    assert wiki_text(
        "Broken: `orders_check`\n\n- 20 of {many} rows\n- In phlo: [the *problem*](https://x.io/a?b=c_d)"
    ) == (
        "Broken: {{orders\\_check}}\n\n* 20 of \\{many\\} rows\n"
        "* In phlo: [the \\*problem\\*|https://x.io/a?b=c_d]"
    )


def test_setup_says_what_is_missing(tmp_path: Path, monkeypatch) -> None:
    for name in ("JIRA_URL", "JIRA_API_TOKEN", "JIRA_PROJECTS"):
        monkeypatch.delenv(name, raising=False)

    def message() -> str:
        found = Jira().setup(tmp_path)
        return found.message if found else ""

    assert "JIRA_URL and JIRA_EMAIL" in message()
    monkeypatch.setenv("JIRA_URL", "acme.atlassian.net")
    assert "whole address" in message()
    monkeypatch.setenv("JIRA_URL", "https://acme.atlassian.net")
    assert "token" in message()
    monkeypatch.setenv("JIRA_API_TOKEN", "a-token")
    assert message() == ""
    monkeypatch.setenv("JIRA_PROJECTS", "Shop data")
    assert "keys of projects" in message()


@pytest.mark.parametrize(
    ("status", "headers", "body", "says"),
    [
        (401, {}, {}, "JIRA_API_TOKEN"),
        (302, {"Location": "http://127.0.0.1:1/login"}, {}, "JIRA_API_TOKEN"),
        (403, {}, {}, "may not make issues"),
        (404, {}, {}, "can't find that"),
        (429, {}, {}, "too many requests"),
        (400, {}, {"errorMessages": ["No."], "errors": {"summary": "Too short"}}, "No. Too short"),
        (500, {}, [], "error 500"),
    ],
)
def test_a_refusal_says_what_would_help(
    jira, tmp_path: Path, status: int, headers: dict[str, str], body: object, says: str
) -> None:
    jira.refuse = (status, headers, body)

    with pytest.raises(IssueTrackerError, match=says):
        Jira().create(tmp_path, "DATA", "Title", "Text")


def test_a_type_that_the_project_lacks_is_said(jira, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("JIRA_ISSUE_TYPE", "Epic poem")

    with pytest.raises(IssueTrackerError, match="valid issue type"):
        Jira().create(tmp_path, "DATA", "Title", "Text")
