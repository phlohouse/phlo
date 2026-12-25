"""SQL that shows or changes the project's settings, on the Query page and in notebooks.

It asks the host for the same things as the Settings page: ``phlo settings list``
and ``phlo settings set``. So a change restarts what reads it, and what does not
start with a new setting gets the old one back.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request
from phlo.hostjobs import store
from phlo.rbac.show import Answer
from phlo.rbac.statements import SetSettings, SettingsStatement, StatementInvalid

from phlo_api.access_sql import AccessView, ChangedFile, answer_rows, read_own_sql
from phlo_api.api.operation_controls import project_root, token_withholds
from phlo_api.api.v1_host_jobs import ask_host, finished_on_host, require_helper
from phlo_api.errors import BackendUnavailableError, ConflictError
from phlo_api.second_factor import require_factor_to_change_it
from phlo_api.sql_access import DataAccess, QueryDeniedError

# A service that starts again can take minutes to say that it works.
_WAITS_SECONDS = 600.0
_LOOKS_SECONDS = 90.0
_LOOKS_EVERY = 0.2
# How the command says where the names are, for someone who has a terminal.
_LIST_COMMAND = "\n\nRun: phlo settings list"
# The service that this code runs in, as phlo's own stack calls it.
_THIS_SERVICE = "phlo-api"


@dataclass
class SettingsWork:
    """Statements about settings that their author may run."""

    subject: str
    # What to change, each as NAME=VALUE. Empty for SHOW SETTINGS.
    asked: list[str]
    answer: Answer | None = None
    did: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    files: list[ChangedFile] = field(default_factory=list)

    @property
    def changes(self) -> bool:
        """Whether this changes something, and does not only show it."""
        return bool(self.asked)

    @property
    def view(self) -> AccessView | None:
        if not self.asked:
            return None
        return AccessView(did=self.did, notes=self.notes, files=self.files)

    @property
    def rows(self) -> dict[str, Any]:
        """The answer as a query engine gives one."""
        return answer_rows(self.answer)


def plan_settings_sql(
    request: Request, subject: str, sql: str, access: DataAccess
) -> SettingsWork | None:
    """Read statements about settings. ``None`` when ``sql`` is about something else.

    Raises ``StatementInvalid`` for what phlo cannot read, and ``QueryDeniedError``
    when this person may not.
    """
    statements = read_own_sql(sql) or []
    if not statements or not all(isinstance(one, SettingsStatement) for one in statements):
        return None
    changes = [one for one in statements if isinstance(one, SetSettings)]
    if len(changes) < len(statements) and len(statements) > 1:
        raise StatementInvalid("Run SHOW SETTINGS by itself.")
    if token_withholds(request, "admin") or not access.may_give_access():
        raise QueryDeniedError(
            f"Only an administrator can see and change the settings.{access.said_role()}",
            code="settings_denied",
        )
    asked = [change for one in changes for change in one.changes]
    names = [change.partition("=")[0] for change in asked]
    if twice := next((name for name in names if names.count(name) > 1), None):
        raise StatementInvalid(f"{twice} is there twice.")
    require_factor_to_change_it(request, asked)
    return SettingsWork(subject=subject, asked=asked)


async def run_settings_sql(work: SettingsWork) -> None:
    """Have the host list the settings or change them, and restart what reads them."""
    if not work.asked:
        listed = (await _look(work, "settings.look", {}))["settings"]
        work.answer = Answer.of(
            ("name", "value", "default", "title"),
            (
                (item["name"], _written(item["value"]), _written(item["default"]), item["title"])
                for item in listed
            ),
        )
        return
    details = {"changes": work.asked}
    plan = await _look(work, "settings.set.look", details)
    work.files = [ChangedFile.model_validate(file) for file in plan["files"]]
    if not work.files:
        work.did = ["Nothing changed, because it is so already."]
        return
    job = await ask_host({"subject": work.subject, "scopes": []}, "settings.set", details)
    if _THIS_SERVICE in plan["restarts"]:
        # Whoever waits for the host here would be gone before it is done.
        work.did = [f"phlo saves this now: {', '.join(map(_in_words, work.asked))}."]
        work.notes = [
            f"{_names(plan['restarts'])} start again with it, so Observatory can be away for a "
            "minute, and a query that is running stops. If one of them does not start, phlo puts "
            "the old settings back. SHOW SETTINGS says how it went."
        ]
        return
    done = await finished_on_host(
        job["id"],
        seconds=_WAITS_SECONDS,
        then="Look at SHOW SETTINGS in a moment.",
        code="settings_change_waits",
    )
    if done.state != "done":
        raise ConflictError(done.said or "The host could not change the settings.")
    work.did = [f"{_in_words(change)}." for change in work.asked]
    work.did += [
        f"{verb} {_names(plan[what])}."
        for verb, what in (("Started", "starts"), ("Restarted", "restarts"), ("Stopped", "stops"))
        if plan[what]
    ]


async def _look(work: SettingsWork, kind: str, details: dict[str, Any]) -> Any:
    """What the host sees now, as soon as it has looked."""
    await require_helper()
    root = project_root()
    until = asyncio.get_running_loop().time() + _LOOKS_SECONDS
    while asyncio.get_running_loop().time() < until:
        seen, looking = await asyncio.to_thread(store.look, root, kind, details, work.subject)
        if seen is not None and not looking:
            if seen.state != "done":
                said = seen.said or "The host could not look at the settings."
                raise ConflictError(said.replace(_LIST_COMMAND, " SHOW SETTINGS lists them."))
            return seen.result
        await asyncio.sleep(_LOOKS_EVERY)
    raise BackendUnavailableError(
        "The host is busy with something else. Try again in a moment.", code="settings_look_waits"
    )


def _in_words(change: str) -> str:
    name, _, value = change.partition("=")
    if not value:
        return f"{name} is back at its default"
    return f"{name} is {json.loads(value) if value.startswith(chr(34)) else value}"


def _names(services: list[str]) -> str:
    *others, last = services
    return f"{', '.join(others)} and {last}" if others else last


def _written(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value)


__all__ = ["SettingsWork", "plan_settings_sql", "run_settings_sql"]
