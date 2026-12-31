"""Making issues in GitHub, against a stand-in for its API."""

from __future__ import annotations

from pathlib import Path

import pytest
from phlo.capabilities.issue_trackers import IssueTracker, IssueTrackerError

from phlo_github.plugin import GitHubProvider
from phlo_github.tracker import GitHubIssues, own_repository


def _places(root: Path) -> list[str]:
    return [place.id for place in GitHubIssues().places(root)]


def _origin(root: Path, url: str) -> None:
    (root / ".git").mkdir(exist_ok=True)
    (root / ".git" / "config").write_text(
        f'[core]\n\tbare = false\n[remote "origin"]\n\turl = {url}\n'
    )


def test_the_plugin_offers_the_tracker() -> None:
    (spec,) = GitHubProvider().get_issue_trackers()

    assert spec.name == "github"
    assert isinstance(spec.provider, IssueTracker)


def test_an_issue_goes_to_the_repository_that_was_chosen(github, tmp_path: Path) -> None:
    made = GitHubIssues().create(tmp_path, "acme/shop-data", "Orders are wrong", "- one\n- two")

    assert (made.label, made.url) == ("#482", "https://github.com/acme/shop-data/issues/482")
    assert github.issues == [
        {"repository": "acme/shop-data", "title": "Orders are wrong", "body": "- one\n- two"}
    ]


def test_closing_says_why_and_happens_once(github, tmp_path: Path) -> None:
    tracker = GitHubIssues()
    made = tracker.create(tmp_path, "acme/shop-data", "Orders are wrong", "Text")

    assert tracker.close(tmp_path, "acme/shop-data", made.label, "It works again.")
    assert github.issues[0]["state"] == "closed"
    assert github.comments == [("/repos/acme/shop-data/issues/482/comments", "It works again.")]
    # Also when a person closed it: there is nothing left to say.
    assert not tracker.close(tmp_path, "acme/shop-data", made.label, "It works again.")
    assert len(github.comments) == 1

    with pytest.raises(IssueTrackerError):
        tracker.close(tmp_path, "acme/shop-data", "#999", "Gone")
    with pytest.raises(IssueTrackerError, match="isn't an issue of"):
        tracker.close(tmp_path, "acme/shop-data", "../482", "Text")


def test_places_are_the_repositories_that_take_issues(github, tmp_path: Path) -> None:
    assert _places(tmp_path) == ["acme/website", "acme/shop-data"]


def test_the_projects_own_repository_comes_first(github, tmp_path: Path, monkeypatch) -> None:
    _origin(tmp_path, "git@127.0.0.1:acme/shop-data.git")

    assert _places(tmp_path) == ["acme/shop-data", "acme/website"]


def test_named_repositories_are_the_only_ones(github, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_ISSUES_REPOSITORIES", "acme/shop-data, acme/other")

    assert _places(tmp_path) == ["acme/shop-data", "acme/other"]
    with pytest.raises(IssueTrackerError, match="acme/website isn't one of"):
        GitHubIssues().create(tmp_path, "acme/website", "Title", "Text")
    assert not github.issues


@pytest.mark.parametrize(
    ("url", "api", "name"),
    [
        ("https://github.com/acme/shop-data.git", "https://api.github.com", "acme/shop-data"),
        ("https://someone@github.com/acme/shop", "https://api.github.com", "acme/shop"),
        ("git@github.com:acme/shop-data.git", "https://api.github.com", "acme/shop-data"),
        ("ssh://git@git.acme.io:22/a/b.git", "https://git.acme.io/api/v3", "a/b"),
        ("https://gitlab.com/acme/shop-data", "https://api.github.com", None),
        ("/srv/git/shop.git", "https://api.github.com", None),
    ],
)
def test_the_origin_is_used_only_when_it_is_on_this_github(
    tmp_path: Path, url: str, api: str, name: str | None
) -> None:
    _origin(tmp_path, url)

    assert own_repository(tmp_path, api) == name


def test_setup_says_what_is_missing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GITHUB_ISSUES_TOKEN", raising=False)
    missing = GitHubIssues().setup(tmp_path)
    assert missing is not None
    assert missing.secrets == ("GITHUB_ISSUES_TOKEN",)

    monkeypatch.setenv("GITHUB_ISSUES_TOKEN", "a-token")
    assert GitHubIssues().setup(tmp_path) is None

    monkeypatch.setenv("GITHUB_ISSUES_REPOSITORIES", "shop-data")
    wrong = GitHubIssues().setup(tmp_path)
    assert wrong is not None
    assert "owner/name" in wrong.message


@pytest.mark.parametrize(
    ("status", "headers", "body", "says"),
    [
        (403, {}, {}, "Issues: Read and write"),
        (403, {"x-ratelimit-remaining": "0"}, {}, "too many requests"),
        (404, {}, {}, "can't find the repository"),
        (410, {}, {}, "turned off"),
        (301, {"Location": "http://127.0.0.1:1/elsewhere"}, {}, "has moved"),
        (422, {}, {"message": "Validation Failed"}, "Validation Failed"),
        (500, {}, [], "error 500"),
    ],
)
def test_a_refusal_says_what_would_help(
    github, tmp_path: Path, status: int, headers: dict[str, str], body: object, says: str
) -> None:
    github.refuse = (status, headers, body)

    with pytest.raises(IssueTrackerError, match=says):
        GitHubIssues().create(tmp_path, "acme/shop-data", "Title", "Text")


def test_a_wrong_token_is_named_and_never_shown(github, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_ISSUES_TOKEN", "very-secret")

    with pytest.raises(IssueTrackerError) as refused:
        GitHubIssues().create(tmp_path, "acme/shop-data", "Title", "Text")
    assert "GITHUB_ISSUES_TOKEN" in str(refused.value)
    assert "very-secret" not in str(refused.value)


def test_no_github_at_all(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_ISSUES_API_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("GITHUB_ISSUES_TOKEN", "a-token")

    with pytest.raises(IssueTrackerError, match="can't reach GitHub"):
        GitHubIssues().places(tmp_path)
