"""What an action changes, shown as it is now and as it would be.

Read with the rights of whoever asks, so a card never shows them more than the page would.
Where phlo cannot tell, the card shows the arguments, which say it all, only less clearly.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import Any

from fastapi import Request
from phlo import project_files

from phlo_api.actions.catalogue import Action, call_of, catalogue
from phlo_api.actions.kept import Difference
from phlo_api.actions.sending import send
from phlo_api.api.operation_controls import project_root
from phlo_api.errors import UnprocessableInputError

# Long enough for a file of the project.
_LONGEST = 128 * 1024
# Arguments that say where, or which version somebody read, and nothing about the change.
_NOT_SHOWN = frozenset({"digest", "env", "expected_digest", "expected_version", "version"})


async def differences(
    request: Request, action: Action, given: Mapping[str, Any]
) -> list[Difference]:
    """What it changes, or nothing where phlo cannot tell beforehand."""
    if action.name == "change_create":
        return await _models(request, given)
    if action.name == "descriptions_save":
        return await _descriptions(request, given)
    if action.name == "job_describe":
        return await _job(request, given)
    if action.name == "data_product_publish":
        return await _publishing(request, given)
    if action.method in {"PUT", "PATCH"} and action.runs == "route":
        return await _fields(request, action, given)
    return []


async def file_now(given: Mapping[str, Any]) -> tuple[str | None, list[Difference]]:
    """A file's text now, and what changes in it."""
    root, path, content = project_root(), str(given["path"]), given["content"]
    try:
        before = await asyncio.to_thread(project_files.read_if_there, root, path)
    except project_files.ProjectFileRefused as exc:
        raise UnprocessableInputError(f"{exc.message}.") from exc
    if not project_files.is_code(path):
        raise UnprocessableInputError(f"{path} is data. Only the project's code changes this way.")
    if before == content:
        raise UnprocessableInputError(f"{path} says that already.")
    return before, [Difference(label=path, before=before, after=content)]


async def _read(request: Request, name: str, given: Mapping[str, Any]) -> Any:
    action = catalogue(request.app).get(name)
    if action is None:
        return None
    answer = await send(request, call_of(action, given, key="look"))
    return answer.body if answer.ok else None


async def _models(request: Request, given: Mapping[str, Any]) -> list[Difference]:
    texts = [{"model": given["model"], "sql": given["sql"]}, *(given.get("also") or ())]
    found = []
    for text in texts:
        now = await _read(
            request,
            "transform_model_source",
            {"env": given["env"], "model_id": text["model"]},
        )
        before = now.get("sql") if isinstance(now, dict) else None
        found.append(Difference(label=text["model"], before=before, after=text["sql"]))
    return found


async def _publishing(request: Request, given: Mapping[str, Any]) -> list[Difference]:
    """What each table has now. A table that lacks something is said at once, not after a yes."""
    if not given.get("declared") and given.get("expected_version") is None:
        raise UnprocessableInputError("Say which version of the data product you looked at.")
    now = await _read(
        request,
        "data_product_publishing",
        {name: given[name] for name in ("product_id", "env", "declared") if name in given},
    )
    if not isinstance(now, dict):
        return []
    tables = now["tables"]
    missing = [
        f"{table['table_id']}: {' '.join(table['lacks'])}"
        for table in tables
        if table["state"] in {"blocked", "review"}
    ]
    if missing:
        raise UnprocessableInputError(f"It cannot be published yet. {' '.join(missing)}")
    if now["state"] == "published":
        raise UnprocessableInputError("It is published already.")
    after = "Published"
    if now["review_required"]:
        after = "Published, once a second person has approved it"
    return [
        Difference(
            label=table["table_id"],
            before="Not published",
            after=" ".join((f"{after}.", *table["has"])),
        )
        for table in tables
        if table["state"] == "ready"
    ]


async def _descriptions(request: Request, given: Mapping[str, Any]) -> list[Difference]:
    now = await _read(request, "asset_detail", {"env": given["env"], "asset_id": given["asset_id"]})
    now = now if isinstance(now, dict) else {}
    columns = {
        one.get("name"): one.get("description")
        for one in now.get("columns") or ()
        if isinstance(one, dict)
    }
    found = []
    if given.get("description") is not None:
        found.append(
            Difference(
                label=str(given["asset_id"]),
                before=_said(now.get("description")),
                after=str(given["description"]),
            )
        )
    if given.get("owner") is not None:
        found.append(
            Difference(label="Owner", before=_said(now.get("owner")), after=str(given["owner"]))
        )
    if given.get("domain") is not None:
        found.append(
            Difference(label="Domain", before=_said(now.get("domain")), after=str(given["domain"]))
        )
    if given.get("freshness_hours") is not None:
        seconds = now.get("freshness_sla_seconds")
        found.append(
            Difference(
                label="Late after",
                before=_said(_hours(seconds / 3600) if seconds else None),
                after=_hours(given["freshness_hours"]) if given["freshness_hours"] else "",
            )
        )
    found += [
        Difference(label=name, before=_said(columns.get(name)), after=str(text))
        for name, text in (given.get("columns") or {}).items()
    ]
    return found


async def _job(request: Request, given: Mapping[str, Any]) -> list[Difference]:
    now = await _read(request, "job", {"env": given["env"], "job_id": given["job_id"]})
    now = now if isinstance(now, dict) else {}
    return [
        Difference(label=label, before=_said(now.get(field)), after=str(given[field]))
        for field, label in (("name", "Name"), ("description", "What it does"))
        if given.get(field) is not None
    ]


async def _fields(request: Request, action: Action, given: Mapping[str, Any]) -> list[Difference]:
    """The fields that differ from what the same address says now, or that it does not say."""
    beside = next(
        (
            one
            for one in catalogue(request.app).values()
            if one.method == "GET" and one.path == action.path
        ),
        None,
    )
    if beside is None:
        return []
    asks = {name: given[name] for name in beside.takes if name in given}
    now = await _read(request, beside.name, asks)
    if not isinstance(now, dict):
        return []
    asked = {
        name: value
        for name, value in given.items()
        if name in action.body_fields and name not in _NOT_SHOWN
    }
    if not any(_has(now, name) for name in asked):
        return []
    # What the address does not say now is shown too, because a person has to see all they allow.
    return [
        Difference(
            label=name.replace("_", " "), before=_said(_field(now, name)), after=_said(value)
        )
        for name, value in asked.items()
        if not _has(now, name) or _field(now, name) != value
    ]


def _parts(now: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [now, *(part for part in now.values() if isinstance(part, dict))]


def _has(now: Mapping[str, Any], name: str) -> bool:
    return any(name in part for part in _parts(now))


def _field(now: Mapping[str, Any], name: str) -> Any:
    return next((part[name] for part in _parts(now) if name in part), None)


def _hours(count: float) -> str:
    return f"{count:g} {'hour' if count == 1 else 'hours'} without a load"


def _said(value: Any) -> str | None:
    if value is None or value == "":
        return None
    text = value if isinstance(value, str) else json.dumps(value, indent=2, default=str)
    return text if len(text) <= _LONGEST else f"{text[:_LONGEST]}…"
