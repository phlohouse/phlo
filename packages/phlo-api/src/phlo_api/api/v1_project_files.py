"""The files of the project, for the people who may change it.

Its code is what they could read in its folder. A file of data shows values that the
tables may hide, so only an administrator opens one here. What can hold a password
is not listed and does not open (:mod:`phlo.project_files`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Query, Request
from phlo import project_files
from phlo.exceptions import redact_sensitive_text
from pydantic import Field

from phlo_api.api.operation_controls import project_root, require_scope
from phlo_api.errors import NotFoundError
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 project files"])

_LISTED = 400
_LINES = 400
_LONGEST_LINE = 400
_FOUND = 60
_LOOKED_IN = 2000


class ProjectEntry(WireModel):
    # From the project's folder.
    path: str
    folder: bool
    size: int = Field(ge=0)
    # A part of what makes the project, and not its data.
    code: bool


class ProjectEntries(WireModel):
    items: list[ProjectEntry]
    # There are more than are listed.
    more: bool


class ProjectText(WireModel):
    path: str
    code: bool
    # Which lines these are, from 1, and how many the file has.
    first_line: int
    line_count: int = Field(ge=0)
    lines: list[str]


class FoundLine(WireModel):
    path: str
    line: int
    text: str


class FoundLines(WireModel):
    items: list[FoundLine]
    more: bool


async def _read(work: Callable[[], Any]) -> Any:
    try:
        return await asyncio.to_thread(work)
    except project_files.ProjectFileRefused as exc:
        raise NotFoundError(f"{exc.message}.") from exc


@router.get("/project-files", response_model=ProjectEntries)
async def v1_project_files(
    request: Request,
    env: Environment = Query(),
    folder: str = Query(default="", max_length=512),
) -> dict[str, Any]:
    """What is in the project's folder, or in a folder of it."""
    require_scope(request, "project:write")
    root = project_root()
    found = await _read(lambda: project_files.list_folder(root, folder, most=_LISTED + 1))
    return {
        "items": [
            {
                "path": one.path,
                "folder": one.folder,
                "size": one.size,
                "code": not one.folder and project_files.is_code(one.path),
            }
            for one in found[:_LISTED]
        ],
        "more": len(found) > _LISTED,
    }


@router.get("/project-files/text", response_model=ProjectText)
async def v1_project_file_text(
    request: Request,
    env: Environment = Query(),
    path: str = Query(min_length=1, max_length=512),
    first_line: int = Query(default=1, ge=1),
) -> dict[str, Any]:
    """Some lines of a file. Passwords in them are left out."""
    code = project_files.is_code(path)
    require_scope(request, "project:write" if code else "admin")
    root = project_root()
    text = await _read(lambda: project_files.read_text(root, path))
    lines = redact_sensitive_text(text).splitlines()
    return {
        "path": path,
        "code": code,
        "first_line": first_line,
        "line_count": len(lines),
        "lines": lines[first_line - 1 : first_line - 1 + _LINES],
    }


@router.get("/project-files/search", response_model=FoundLines)
async def v1_project_files_search(
    request: Request,
    env: Environment = Query(),
    text: str = Query(min_length=2, max_length=200),
) -> dict[str, Any]:
    """The lines of the project's code that have some text in them."""
    require_scope(request, "project:write")
    root, wanted = project_root(), text.casefold()

    def look() -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for one in project_files.list_folder(root, most=_LOOKED_IN):
            if one.folder or not project_files.is_code(one.path):
                continue
            try:
                content = redact_sensitive_text(project_files.read_text(root, one.path))
            except project_files.ProjectFileRefused:
                continue
            found += [
                {"path": one.path, "line": number, "text": line.strip()[:_LONGEST_LINE]}
                for number, line in enumerate(content.splitlines(), 1)
                if wanted in line.casefold()
            ]
            if len(found) > _FOUND:
                break
        return found

    found = await asyncio.to_thread(look)
    return {"items": found[:_FOUND], "more": len(found) > _FOUND}


__all__ = ["router"]
