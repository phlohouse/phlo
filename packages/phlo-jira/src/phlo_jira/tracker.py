"""Makes issues in Jira projects, with a token that the project keeps as a secret.

It speaks version 2 of Jira's API, which Jira Cloud and Jira Data Center both have.
"""

from __future__ import annotations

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

from phlo_jira.settings import get_settings

TOKEN = "JIRA_API_TOKEN"
_ISSUE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*-[0-9]+$")
_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
# Jira refuses a longer or a broken title.
_LONGEST_TITLE = 255
_PIECE = re.compile(r"\[(?P<words>[^\]\n]+)\]\((?P<url>https?://[^)\s]+)\)|`(?P<code>[^`\n]+)`")
_MARKUP = re.compile(r"([\\{}\[\]*_|~^!+?])")


class Jira:
    """The ``issue_tracker`` for Jira Cloud and Jira Data Center."""

    title = "Jira"
    readers = "Anyone who can open the project in Jira can read it."

    def setup(self, root: Path) -> IssueSetup | None:
        """Return what is missing: the address, the token, or a project written the wrong way."""
        settings = get_settings(root)
        if not settings.jira_url:
            return IssueSetup(
                message=(
                    "phlo needs the address of your Jira. "
                    "Write JIRA_URL and JIRA_EMAIL under env: in phlo.yaml."
                )
            )
        address = urlsplit(settings.jira_url)
        if address.scheme not in {"http", "https"} or not address.hostname:
            return IssueSetup(
                message="JIRA_URL has to be a whole address, such as https://acme.atlassian.net."
            )
        for key in settings.projects():
            if not _KEY.match(key):
                return IssueSetup(
                    message=f"JIRA_PROJECTS has {key!r}. Write the keys of projects, such as DATA."
                )
        try:
            token = project_secret_lookup(root)(TOKEN)
        except SecretReferenceError as exc:
            return IssueSetup(message=f"phlo can't read the project's secrets: {exc}")
        if not token:
            return IssueSetup(message="phlo needs a token from Jira.", secrets=(TOKEN,))
        return None

    def places(self, root: Path) -> list[IssuePlace]:
        """Return the projects that phlo.yaml names, or those that the account sees."""
        if named := get_settings(root).projects():
            return [IssuePlace(id=key, label=key) for key in named]
        found = self._ask(root, "GET", "/project", None)
        return [
            IssuePlace(id=str(one["key"]), label=f"{one['name']} ({one['key']})")
            for one in found
            if not one.get("archived")
        ]

    def create(self, root: Path, place: str, title: str, text: str) -> MadeIssue:
        """Make an issue in the project with the key ``place``."""
        settings = get_settings(root)
        named = settings.projects()
        if not _KEY.match(place) or (named and place not in named):
            raise IssueTrackerError(f"{place} isn't one of the projects for issues.")
        made = self._ask(
            root,
            "POST",
            "/issue",
            {
                "fields": {
                    "project": {"key": place},
                    "issuetype": {"name": settings.jira_issue_type},
                    "summary": " ".join(title.split())[:_LONGEST_TITLE],
                    "description": wiki_text(text),
                }
            },
        )
        key = str(made["key"])
        return MadeIssue(label=key, url=f"{settings.jira_url.rstrip('/')}/browse/{key}")

    def close(self, root: Path, place: str, label: str, why: str) -> bool:
        """Move the issue ``label``, such as ``DATA-12``, to a finished state, and say why.

        Each project names its own states. phlo takes the first step that ends in one that Jira
        counts as done.
        """
        if not _ISSUE.match(label) or not label.startswith(f"{place}-"):
            raise IssueTrackerError(f"{label} isn't an issue of {place}.")
        status = self._ask(root, "GET", f"/issue/{label}?fields=status", None)["fields"]["status"]
        if _is_done(status):
            return False
        steps = self._ask(root, "GET", f"/issue/{label}/transitions", None)["transitions"]
        step = next((one for one in steps if _is_done(one["to"])), None)
        if step is None:
            raise IssueTrackerError(
                f"Jira offers no way to finish {label} from {status.get('name', 'where it is')}."
            )
        self._ask(
            root, "POST", f"/issue/{label}/transitions", {"transition": {"id": str(step["id"])}}
        )
        # Said last, so that a second try never says it twice.
        self._ask(root, "POST", f"/issue/{label}/comment", {"body": wiki_text(why)})
        return True

    def _ask(self, root: Path, method: str, path: str, body: dict[str, Any] | None) -> Any:
        settings = get_settings(root)
        try:
            token = project_secret_lookup(root)(TOKEN)
        except SecretReferenceError as exc:
            raise IssueTrackerError(f"phlo can't read the project's secrets: {exc}") from exc
        if not token:
            raise IssueTrackerError(f"{TOKEN} is not set. Set it with: phlo secrets set {TOKEN}")
        headers = {"Accept": "application/json"}
        if not settings.jira_email:
            headers["Authorization"] = f"Bearer {token}"
        try:
            answer = requests.request(
                method,
                f"{settings.jira_url.rstrip('/')}/rest/api/2{path}",
                json=body,
                headers=headers,
                auth=(settings.jira_email, token) if settings.jira_email else None,
                timeout=settings.jira_timeout_seconds,
                # Jira sends people who aren't signed in to a page. That is no answer.
                allow_redirects=False,
            )
        except requests.Timeout as exc:
            made = path.endswith("/issue")
            raise IssueTrackerError(_no_answer(made=made), unsure=made) from exc
        except requests.RequestException as exc:
            raise IssueTrackerError(f"phlo can't reach {settings.jira_url}.") from exc
        if answer.status_code == 204:
            return None
        if answer.status_code in {200, 201}:
            try:
                return answer.json()
            except ValueError as exc:
                raise IssueTrackerError(
                    "The address in JIRA_URL doesn't answer like Jira."
                ) from exc
        raise IssueTrackerError(_refusal(answer))


def _is_done(status: dict[str, Any]) -> bool:
    """Return whether Jira counts this state as finished, whatever a project calls it."""
    return (status.get("statusCategory") or {}).get("key") == "done"


def wiki_text(text: str) -> str:
    """Return Markdown lists, links and code as Jira writes them, and all else as plain text."""
    lines = []
    for line in text.splitlines():
        bullet = line.startswith(("- ", "* "))
        words = line[2:] if bullet else line
        done, at = "", 0
        for piece in _PIECE.finditer(words):
            done += _plain(words[at : piece.start()])
            if piece["code"] is not None:
                done += "{{" + _plain(piece["code"]) + "}}"
            else:
                done += f"[{_plain(piece['words'])}|{piece['url']}]"
            at = piece.end()
        lines.append(("* " if bullet else "") + done + _plain(words[at:]))
    return "\n".join(lines)


def _plain(words: str) -> str:
    """Return words without the marks that Jira would read as its own."""
    return _MARKUP.sub(r"\\\1", words)


def _no_answer(*, made: bool) -> str:
    if made:
        return (
            "Jira took too long to answer. The issue may have been made, "
            "so look there before you try again."
        )
    return "Jira took too long to answer. Try again."


def _refusal(answer: requests.Response) -> str:
    """Return why Jira refused, and what would help."""
    status = answer.status_code
    if status == 401 or 300 <= status < 400:
        return f"Jira refuses the token in {TOKEN}, or JIRA_EMAIL is not its account."
    if status == 403:
        return "The Jira account may not make issues there."
    if status == 404:
        return "Jira can't find that, or JIRA_URL is not the address of a Jira."
    if status == 429:
        return "Jira has had too many requests. Try again in a few minutes."
    try:
        said = answer.json()
        words = [*said.get("errorMessages", []), *said.get("errors", {}).values()]
    except (ValueError, AttributeError):
        words = []
    told = " ".join(str(word) for word in words)
    return f"Jira did not make it: {told}" if told else f"Jira answered with error {status}."
