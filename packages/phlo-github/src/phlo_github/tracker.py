"""Makes issues in GitHub repositories, with a token that the project keeps as a secret."""

from __future__ import annotations

import configparser
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests
from phlo.capabilities.issue_trackers import (
    IssuePlace,
    IssueSetup,
    IssueTrackerError,
    MadeIssue,
)
from phlo.config.secret_references import SecretReferenceError, project_secret_lookup

from phlo_github.settings import GitHubSettings, get_settings

TOKEN = "GITHUB_ISSUES_TOKEN"
_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_NUMBER = re.compile(r"^#[0-9]+$")
_REMOTE = re.compile(r"^(?:[a-z+]+://)?(?:[^@/]+@)?(?P<host>[^/:]+)(?::\d+/|[:/])(?P<path>.+)$")
# GitHub gives at most 100 in one answer. A token for more needs the setting.
_MOST = 100


class GitHubIssues:
    """The ``issue_tracker`` for GitHub.com and GitHub Enterprise."""

    title = "GitHub Issues"
    readers = "Anyone who can read the repository can read it."

    def setup(self, root: Path) -> IssueSetup | None:
        """Return what is missing: the token, or a repository written the wrong way."""
        try:
            token = project_secret_lookup(root)(TOKEN)
        except SecretReferenceError as exc:
            return IssueSetup(message=f"phlo can't read the project's secrets: {exc}")
        if not token:
            return IssueSetup(
                message="phlo needs a token from GitHub that may write issues.", secrets=(TOKEN,)
            )
        for name in get_settings(root).repositories():
            if not _REPOSITORY.match(name):
                return IssueSetup(
                    message=(
                        f"GITHUB_ISSUES_REPOSITORIES has {name!r}. "
                        "Write each repository as owner/name, such as acme/shop-data."
                    )
                )
        return None

    def places(self, root: Path) -> list[IssuePlace]:
        """Return the project's repositories, or those that the token reaches."""
        settings = get_settings(root)
        if named := settings.repositories():
            return [IssuePlace(id=name, label=name) for name in named]
        found = self._ask(
            root, "GET", f"/user/repos?sort=pushed&direction=desc&per_page={_MOST}", None
        )
        names = [
            str(repo["full_name"])
            for repo in found
            if repo.get("has_issues") and not repo.get("archived")
        ]
        # The project's own repository is the likeliest, wherever GitHub lists it.
        own = own_repository(root, settings.github_issues_api_url)
        if own in names:
            names.remove(own)
            names.insert(0, own)
        return [IssuePlace(id=name, label=name) for name in names]

    def create(self, root: Path, place: str, title: str, text: str) -> MadeIssue:
        """Make an issue in the repository ``place``."""
        named = get_settings(root).repositories()
        if not _REPOSITORY.match(place) or (named and place not in named):
            raise IssueTrackerError(f"{place} isn't one of the repositories for issues.")
        made = self._ask(root, "POST", f"/repos/{place}/issues", {"title": title, "body": text})
        return MadeIssue(label=f"#{made['number']}", url=str(made["html_url"]))

    def close(self, root: Path, place: str, label: str, why: str) -> bool:
        """Close the issue ``label``, such as ``#482``, with a comment, unless it is closed."""
        if not _REPOSITORY.match(place) or not _NUMBER.match(label):
            raise IssueTrackerError(f"{label} isn't an issue of {place}.")
        issue = f"/repos/{place}/issues/{label.removeprefix('#')}"
        if self._ask(root, "GET", issue, None)["state"] == "closed":
            return False
        self._ask(root, "PATCH", issue, {"state": "closed", "state_reason": "completed"})
        # Said last, so that a second try never says it twice.
        self._ask(root, "POST", f"{issue}/comments", {"body": why})
        return True

    def _ask(self, root: Path, method: str, path: str, body: dict[str, str] | None) -> Any:
        settings = get_settings(root)
        try:
            token = project_secret_lookup(root)(TOKEN)
        except SecretReferenceError as exc:
            raise IssueTrackerError(f"phlo can't read the project's secrets: {exc}") from exc
        if not token:
            raise IssueTrackerError(f"{TOKEN} is not set. Set it with: phlo secrets set {TOKEN}")
        try:
            answer = requests.request(
                method,
                f"{settings.github_issues_api_url.rstrip('/')}{path}",
                json=body,
                headers={
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {token}",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                timeout=settings.github_issues_timeout_seconds,
                # An answer from elsewhere is no issue, and the token is for GitHub alone.
                allow_redirects=False,
            )
        except requests.Timeout as exc:
            made = path.endswith("/issues")
            raise IssueTrackerError(_no_answer(made=made), unsure=made) from exc
        except requests.RequestException as exc:
            raise IssueTrackerError("phlo can't reach GitHub.") from exc
        if answer.status_code in {200, 201}:
            try:
                return answer.json()
            except ValueError as exc:
                raise IssueTrackerError(
                    "The address in GITHUB_ISSUES_API_URL doesn't answer like GitHub."
                ) from exc
        raise IssueTrackerError(_refusal(answer, settings))


def own_repository(root: Path, api_url: str) -> str | None:
    """Return ``owner/name`` of the project's origin when it is on this GitHub."""
    config = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        config.read(root / ".git" / "config", encoding="utf-8")
        url = config.get('remote "origin"', "url", fallback="")
    except (OSError, configparser.Error, UnicodeDecodeError):
        return None
    if not (match := _REMOTE.match(url)):
        return None
    api = urlsplit(api_url).hostname or ""
    if match["host"].lower() != ("github.com" if api == "api.github.com" else api):
        return None
    path = match["path"].strip("/").removesuffix(".git")
    return path if _REPOSITORY.match(path) else None


def _no_answer(*, made: bool) -> str:
    if made:
        return (
            "GitHub took too long to answer. The issue may have been made, "
            "so look there before you try again."
        )
    return "GitHub took too long to answer. Try again."


def _refusal(answer: requests.Response, settings: GitHubSettings) -> str:
    """Return why GitHub refused, and what would help."""
    status = answer.status_code
    if status == 401:
        return f"GitHub refuses the token in {TOKEN}. It may have expired."
    if status in {403, 429} and answer.headers.get("x-ratelimit-remaining") == "0":
        return "GitHub has had too many requests with this token. Try again in an hour."
    if status == 403:
        return "The GitHub token may not write issues there. It needs Issues: Read and write."
    if status == 404:
        return "GitHub can't find the repository, or the token may not see it."
    if status == 410:
        return "Issues are turned off in that repository."
    if 300 <= status < 400:
        return "The repository has moved. Use its new name."
    try:
        said = str(answer.json().get("message") or "")
    except (ValueError, AttributeError):
        said = ""
    return f"GitHub did not make it: {said}" if said else f"GitHub answered with error {status}."
