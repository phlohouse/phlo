"""What the chat can read of the project's files, and what it can offer to do.

The model never does any of it. An offer is kept with the answer, the page shows what
exactly would happen, and it happens when the person presses the button
(:mod:`phlo_api.api.v1_assistant_acts`).
"""

from __future__ import annotations

import asyncio
import difflib
import shlex
from bisect import insort
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from phlo import project_files
from phlo.capabilities.model_providers import ModelTool, ModelUnavailable
from phlo.hostjobs.kinds import AFileText, AShellCommand, ManyLoads
from pydantic import ValidationError

from phlo_api.api.operation_controls import project_root
from phlo_api.assistant.asking import CODE, FILE_DATA, TEXT, Asking, answer_shape
from phlo_api.assistant.descriptions import columns_of_people, drafting
from phlo_api.assistant.lookups import LookupRefused

_MOST_OFFERS = 6
# As many as one change holds.
_MOST_MODELS = 20
_LONGEST_TEXT = 100 * 1024
# More of them make a list that nobody reads. The rest can come after these are saved.
_MOST_DESCRIBED = 50
# A company's model answers several questions at once. One's own server has them wait.
_AT_ONCE = 4
_LONGEST_WORDS = 2000
_YES = {"yes", "true", "1"}

_PATH = {"type": "string", "description": "From the project's folder, such as workflows/shop.py"}
_WHY = {
    "type": "string",
    "description": "One short sentence for the person: what this does for them.",
}
_READS = (
    ModelTool(
        "list_files",
        "The files and folders of the project, with their sizes. It shows which files a source has.",
        answer_shape(folder={"type": "string", "description": "A folder, or empty for all."}),
    ),
    ModelTool(
        "read_file",
        "A file of the project, such as the Python that loads a table or a file of its source.",
        answer_shape(
            path=_PATH, first_line={"type": "string", "description": "1, or further down."}
        ),
    ),
    ModelTool(
        "search_files",
        "Lines of the project's code that have some text in them.",
        answer_shape(text=TEXT),
    ),
)
_EDIT = ModelTool(
    "offer_edit",
    "Offer a change to one file of the project, as a button for the person. Read the file first. "
    "Use it again for another place in the same file.",
    answer_shape(
        path=_PATH,
        find={
            "type": "string",
            "description": "A piece of the file as it is now, copied exactly, long enough to be "
            "there once. Empty for a new file.",
        },
        replace={"type": "string", "description": "What to put there, or all of a new file."},
        why=_WHY,
    ),
)
_LOAD = ModelTool(
    "offer_load",
    "Offer to load tables, or to load them again, as a button for the person.",
    answer_shape(
        tables={"type": "string", "description": "schema.table, several with commas between them."},
        first_day={
            "type": "string",
            "description": "YYYY-MM-DD for tables that are loaded by day, otherwise empty.",
        },
        last_day={"type": "string", "description": "The last day, also when it is only one."},
        onwards={"type": "string", "description": "yes to also load all that is built from them."},
        why=_WHY,
    ),
)
_WORDS = ModelTool(
    "offer_descriptions",
    "Draft what tables and their columns are, for all of them at once, and offer to save it. "
    "The page shows every draft, and the person can change each before saving. It can take "
    "minutes, so use it once, and do not look at the tables first.",
    answer_shape(
        tables={
            "type": "string",
            "description": "schema.table, several with commas between them. Empty for every table.",
        },
        rewrite={
            "type": "string",
            "description": "yes to also write anew what has a description already. "
            "Only when the person asks for that.",
        },
        why=_WHY,
    ),
)
_COMMAND = ModelTool(
    "offer_command",
    "Offer to run a shell command in the project's folder, as a button for the person. "
    "Its python and phlo are on the path. For what no other tool does.",
    answer_shape(command=TEXT, why=_WHY),
)
_TAKE_BACK = ModelTool(
    "take_back_offers",
    "Take back all that you offered in this answer, when you found out that it does not help.",
    answer_shape(),
)


def tools_for(asking: Asking) -> list[ModelTool]:
    """The tools that this person's answer may use."""
    may = asking.may
    files = may.code and asking.assistant.settings.show_files
    offers = [
        *((_EDIT,) if files else ()),
        *((_WORDS,) if may.code else ()),
        *((_LOAD,) if may.loads else ()),
        *((_COMMAND,) if may.here else ()),
    ]
    return [*(_READS if files else ()), *offers, *((_TAKE_BACK,) if offers else ())]


def limits_for(asking: Asking) -> str:
    """What the model has to know about what it cannot offer, or nothing."""
    may, settings = asking.may, asking.assistant.settings
    said = []
    if may.code and not settings.show_files:
        said.append("You do not see the project's files, because a setting keeps them from you.")
    if may.code and settings.show_files and not (may.data and settings.show_rows):
        said.append("You see the names of data files and not what is in them.")
    if not may.here:
        said.append(
            "You cannot offer to run commands or to change files other than the SQL of models. "
            f"The reason: {may.why_not_here} When that is in the way, tell the person."
        )
    return " ".join(said)


class Project:
    """The files and the offers of one answer."""

    def __init__(
        self,
        asking: Asking,
        step: Callable[[str, str], Awaitable[None]],
        asset_of: Callable[[str], str],
        assets: Sequence[str],
        so_far: Callable[[], Awaitable[None]],
    ) -> None:
        self.asking = asking
        self.offers: list[dict[str, Any]] = []
        self._step, self._asset_of = step, asset_of
        self._assets, self._so_far = assets, so_far
        self.does: dict[str, Callable[[Mapping[str, str]], Awaitable[str]]] = {
            "list_files": self._list,
            "read_file": self._read,
            "search_files": self._search,
            "offer_edit": self._edit,
            "offer_load": self._load,
            "offer_descriptions": self._describe,
            "offer_command": self._command,
            "take_back_offers": self._take_back,
        }

    async def _list(self, given: Mapping[str, str]) -> str:
        folder = _plain(given["folder"])
        folder = "" if folder in {".", "/"} else folder
        await self._step("file", f"The files in {folder or 'the project'}")
        found = await self.asking.lookups.get("project-files", folder=folder)
        self.asking.show("the names of the project's files")
        lines = [
            f"{item['path']}/" if item["folder"] else f"{item['path']} ({item['size']} bytes)"
            for item in found["items"]
        ]
        more = "\nThere are more. List one folder to see the rest." if found["more"] else ""
        return ("\n".join(lines) or "It is empty.") + more

    async def _read(self, given: Mapping[str, str]) -> str:
        path = _plain(given["path"])
        code = project_files.is_code(path)
        if not code and not self.asking.assistant.settings.show_rows:
            return (
                f"{path} is data, and a setting keeps rows from you. You may know that it is there, "
                "and not what is in it."
            )
        await self._step("file", path)
        first = given["first_line"].strip()
        found = await self.asking.lookups.get(
            "project-files/text", path=path, first_line=int(first) if first.isdecimal() else 1
        )
        self.asking.show(CODE if code else FILE_DATA)
        last = found["first_line"] + len(found["lines"]) - 1
        return "\n".join(
            [f"{path}, lines {found['first_line']} to {last} of {found['line_count']}:"]
            + found["lines"]
        )

    async def _search(self, given: Mapping[str, str]) -> str:
        await self._step("search", f"“{given['text']}” in the project’s code")
        found = await self.asking.lookups.get("project-files/search", text=given["text"])
        self.asking.show(CODE)
        lines = [f"{item['path']}:{item['line']}: {item['text']}" for item in found["items"]]
        return "\n".join(lines) or "No code has that in it."

    async def _edit(self, given: Mapping[str, str]) -> str:
        path, find, put = _plain(given["path"]), given["find"], given["replace"]
        models = {
            item["path"]: item["asset_id"]
            for item in (await self.asking.lookups.get("transform"))["models"]
        }
        model = models.get(path)
        if model is None and not self.asking.may.here:
            raise LookupRefused(
                f"{path} is not the SQL of a model. {self.asking.may.why_not_here}".strip()
            )
        root = project_root()
        try:
            before = project_files.read_if_there(root, path)
        except project_files.ProjectFileRefused as exc:
            raise LookupRefused(f"{exc.message}.") from exc
        if not project_files.is_code(path):
            raise LookupRefused(
                f"{path} is data. Change it with a command, or where it comes from."
            )
        offer = next((one for one in self.offers if path in _paths(one)), None)
        file = next((one for one in offer["files"] if one["path"] == path), None) if offer else None
        content = _edited(path, file["content"] if file else before, find, put)
        if model is None:
            _fits(AFileText, path=path, was=project_files.NEW, content=content)
        if file is not None:
            file["content"] = content
        elif model is not None and (offer := self._of_kind("models")):
            # Models that change together are tried and go live together.
            if len(offer["files"]) >= _MOST_MODELS:
                raise LookupRefused(
                    f"One change holds {_MOST_MODELS} models. Let the person do these first."
                )
            offer["files"].append(_file(path, before, content, model))
        else:
            offer = self._add(
                kind="models" if model else "file",
                why=_line(given["why"]),
                files=[_file(path, before, content, model)],
            )
        assert offer is not None
        for one in offer["files"]:
            one["added"], one["removed"] = _counts(one["before"], one["content"])
        await self._step("offer", f"A change to {path}")
        return _OFFERED

    async def _load(self, given: Mapping[str, str]) -> str:
        names = [name.strip() for name in given["tables"].split(",") if name.strip()]
        first, last = given["first_day"].strip() or None, given["last_day"].strip() or None
        details = {
            "tables": [self._asset_of(name) for name in names],
            "first_day": first,
            "last_day": last or first,
            "onwards": given["onwards"].strip().lower() in _YES,
        }
        _fits(ManyLoads, **details)
        days = f" for {first}" + (f" to {last}" if last and last != first else "") if first else ""
        self._add(kind="load", why=_line(given["why"]), **details)
        await self._step("offer", f"Loading {', '.join(details['tables'])}{days}")
        return _OFFERED

    async def _describe(self, given: Mapping[str, str]) -> str:
        if self._of_kind("descriptions"):
            raise LookupRefused("You offered descriptions already. Let the person save them first.")
        names = [name.strip() for name in given["tables"].split(",") if name.strip()]
        rewrite = given["rewrite"].strip().lower() in _YES
        assets = list(dict.fromkeys(self._asset_of(name) for name in names)) or self._assets
        await self._step("table", "Which tables and columns have no description")
        todo = await self._to_describe(assets, rewrite, named=bool(names))
        if not todo:
            return "All of that has a description already. With rewrite, they are written anew."
        now, later = todo[:_MOST_DESCRIBED], todo[_MOST_DESCRIBED:]
        drafts: list[dict[str, Any]] = []
        trouble = await self._draft(now, drafts, rewrite, _line(given["why"]))
        if not drafts:
            raise LookupRefused(trouble or "The model wrote nothing that can be used.")
        columns = [(one["table"], column) for one in drafts for column in one["columns"]]
        await self._step("offer", f"Drafts for {len(drafts)} tables, {len(columns)} columns")
        unsure = [
            f"{one['table']}: {one['description']['unsure']}"
            for one in drafts
            if one["description"] and one["description"]["unsure"]
        ]
        unsure += [
            f"{table}.{one['name']}: {one['unsure']}" for table, one in columns if one["unsure"]
        ]
        said = [
            f"The page now shows drafts for {len(drafts)} tables and {len(columns)} columns, with "
            "a button that saves them. The person can change or leave out each one first. "
            "Do not write them in your answer.",
        ]
        if unsure:
            said += [f"The drafts say that {len(unsure)} need a look, such as:", *unsure[:8]]
        if later and rewrite:
            # These have descriptions, so nothing but their names tells which are still to come.
            names = [table["relation"] or table["id"] for table in later]
            said.append(
                f"{len(later)} more are to come once these are saved. Name them in your answer, "
                f"so that you know which: {', '.join(names)}"
            )
        elif later:
            said.append(f"{len(later)} more tables have none. Offer those once these are saved.")
        if trouble:
            said.append(f"It stopped before all were drafted: {trouble}")
        return "\n".join(said)

    async def _to_describe(
        self, assets: Sequence[str], rewrite: bool, *, named: bool
    ) -> list[dict[str, Any]]:
        """The tables that something is to be said about."""
        found: dict[str, dict[str, Any]] = {}

        async def look(asset: str) -> None:
            try:
                table = await self.asking.lookups.table(asset)
            except LookupRefused:
                if named:
                    raise
                return
            # Phlo also keeps track of things that are no table, such as a file it writes.
            if table["relation"] is None and not named:
                return
            said = [table["description"], *(one["description"] for one in columns_of_people(table))]
            if rewrite or not all(said):
                found[asset] = table

        await _some_at_once(assets, look, _AT_ONCE)
        return [found[asset] for asset in assets if asset in found]

    async def _draft(
        self,
        tables: Sequence[dict[str, Any]],
        drafted: list[dict[str, Any]],
        rewrite: bool,
        why: str,
    ) -> str | None:
        """Draft all of it, and say why when the model gave up before the end."""

        async def draft(table: dict[str, Any]) -> None:
            before = {column["name"]: column["description"] for column in table["columns"]}
            wanted = [
                column
                for column in columns_of_people(table)
                if rewrite or not column["description"]
            ]
            result: dict[str, Any] = {"columns": []}
            whole = rewrite or not table["description"]
            async for _ in drafting(self.asking, table, wanted, result, whole=whole):
                pass
            about = result.get("description") or {"text": ""}
            if about["text"] or result["columns"]:
                words: dict[str, Any] = {
                    "asset_id": table["id"],
                    "table": table["relation"] or table["id"],
                    "description": _words(about, table["description"]) if about["text"] else None,
                    "columns": [
                        {"name": one["name"], **_words(one, before[one["name"]])}
                        for one in result["columns"]
                    ],
                }
                # They come in as they are ready, and people look for a name.
                insort(drafted, words, key=lambda one: one["table"])
                if not self._of_kind("descriptions"):
                    self._add(kind="descriptions", why=why, tables=drafted)
            # Whoever stops it keeps what is there.
            await self._so_far()
            await self.asking.doing(f"Described {len(drafted)} of {len(tables)} tables")

        at_once = 1 if self.asking.assistant.writer.stays_here else _AT_ONCE
        try:
            await _some_at_once(tables, draft, at_once)
        except ModelUnavailable as exc:
            return str(exc)
        return None

    async def _command(self, given: Mapping[str, str]) -> str:
        command = given["command"].strip()
        _fits(AShellCommand, command=command)
        self._add(kind="command", why=_line(given["why"]), command=command)
        await self._step("offer", f"Running {_first_words(command)}")
        return _OFFERED

    async def _take_back(self, _: Mapping[str, str]) -> str:
        self.offers.clear()
        await self._step("offer", "Took back what it had offered")
        return "The page shows none of it any more."

    def _of_kind(self, kind: str) -> dict[str, Any] | None:
        return next((one for one in self.offers if one["kind"] == kind), None)

    def _add(self, **offer: Any) -> dict[str, Any]:
        if len(self.offers) >= _MOST_OFFERS:
            raise LookupRefused("There are enough offers. Let the person do these first.")
        same = next(
            (one for one in self.offers if {**one, "why": ""} == {**_NOT_DONE, **offer, "why": ""}),
            None,
        )
        if same is None:
            self.offers.append({**_NOT_DONE, **offer})
        return same or self.offers[-1]


_OFFERED = (
    "The page now shows this to the person with a button. Nothing has happened, and it only "
    "happens when they press it. You then hear how it went and can go on."
)
# What becomes of an offer: the change it was kept as, the host's job, and the one that undid it.
_NOT_DONE: Mapping[str, Any] = {"change": None, "job": None, "undo_job": None}


async def _some_at_once[T](
    items: Sequence[T], work: Callable[[T], Awaitable[None]], most: int
) -> None:
    """Work on all of ``items``. The first that goes wrong ends the others."""
    left = iter(items)

    async def worker() -> None:
        for item in left:
            await work(item)

    workers = [asyncio.create_task(worker()) for _ in range(most)]
    try:
        await asyncio.gather(*workers)
    finally:
        for one in workers:
            one.cancel()
        await asyncio.gather(*workers, return_exceptions=True)


def _words(draft: Mapping[str, str], before: str | None) -> dict[str, Any]:
    return {"text": draft["text"][:_LONGEST_WORDS], "unsure": draft["unsure"], "before": before}


def _paths(offer: Mapping[str, Any]) -> list[str]:
    return [file["path"] for file in offer.get("files", ())]


def _plain(path: str) -> str:
    """The path without the project's own folder, which errors have in front of it."""
    here = Path(path.strip().strip("`'\""))
    root = project_root()
    if here.is_absolute() and here.is_relative_to(root):
        here = here.relative_to(root)
    return here.as_posix()


def _file(path: str, before: str | None, content: str, model: str | None) -> dict[str, Any]:
    return {"path": path, "model": model, "before": before, "content": content}


def _edited(path: str, now: str | None, find: str, put: str) -> str:
    if now is None:
        if find:
            raise LookupRefused(f"There is no file {path}. Leave find empty to make one.")
        content = put
    else:
        if not find:
            raise LookupRefused(f"{path} is there already. Say which piece of it to replace.")
        times = now.count(find)
        if times != 1:
            raise LookupRefused(
                f"That piece is {times} times in {path}, and has to be there once. "
                "Read the file and copy more of it."
            )
        content = now.replace(find, put)
    if content == now:
        raise LookupRefused("That changes nothing.")
    if len(content.encode()) > _LONGEST_TEXT:
        raise LookupRefused(f"{path} is too long to change from here.")
    return content


def _counts(before: str | None, after: str) -> tuple[int, int]:
    diff = list(
        difflib.unified_diff((before or "").splitlines(), after.splitlines(), lineterm="", n=0)
    )[2:]
    return sum(line[0] == "+" for line in diff), sum(line[0] == "-" for line in diff)


def _fits(kind: Any, **details: Any) -> None:
    try:
        kind.model_validate(details)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise LookupRefused(f"{'.'.join(map(str, first['loc']))}: {first['msg']}") from exc


def _line(text: str) -> str:
    return " ".join(text.split())[:300]


def _first_words(command: str) -> str:
    try:
        words = shlex.split(command.splitlines()[0])
    except ValueError:
        words = command.split()
    return " ".join(words[:4])[:80]


__all__ = ["Project", "limits_for", "tools_for"]
