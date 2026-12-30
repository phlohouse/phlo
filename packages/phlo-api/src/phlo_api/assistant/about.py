"""What a table or a problem is, in words for the model, with where each thing can be seen."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from phlo_api.assistant.asking import CODE, ERROR_TEXT, ROWS, Asking, when
from phlo_api.assistant.failures import Models, models_of, story_of
from phlo_api.assistant.lookups import LookupRefused
from phlo_api.assistant.outcomes import KINDS, offered

_TABLES = 2
_INPUTS = 5
_ROWS = 5
_CHANGES = 6
_CHANGES_WITH_LINES = 3
_LONGEST_WORDS = 4000
_NUMBER = re.compile(r"S(\d+)")
_KINDS = {
    "load": "Loads fail.",
    "check": "A check of a table fails.",
    "late": "A table is late.",
    "report": "A person reported it, because phlo cannot see it.",
}


@dataclass
class Sources:
    """Where things were seen. The model names them by number, so that it cannot make one up."""

    found: list[dict[str, str]] = field(default_factory=list)

    def add(self, kind: str, of: str) -> str:
        """The number of a source, such as S3."""
        source = {"kind": kind, "of": of}
        if source not in self.found:
            self.found.append(source)
        return f"S{self.found.index(source) + 1}"

    def called(self, name: object) -> dict[str, str] | None:
        """The source that the model means, or None when there is no such one."""
        match = _NUMBER.search(str(name))
        number = int(match.group(1)) if match else 0
        return self.found[number - 1] if 0 < number <= len(self.found) else None


@dataclass
class AboutProblem:
    problem: Mapping[str, Any]
    text: str
    sources: Sources
    # The SQL of the models that may be to blame.
    models: Models


async def about_problem(
    asking: Asking, problem_id: str, *, since: bool = False, rows: bool = True, before: bool = True
) -> AboutProblem:
    """All that phlo knows of a problem.

    ``since`` adds what was done about it. Without ``rows``, nothing in it comes from rows, and
    without ``before``, what was found the last time stays out.
    """
    problem = await asking.lookups.get(f"problems/{quote(problem_id, safe='')}")
    sources = Sources()
    asking.show("what the problem is, with its notes and the earlier times")
    parts = [_said_of(asking, problem), _people(problem), _earlier(problem, sources)]
    # What was found in rows goes where rows may go, and what is made of it is as private.
    sees_rows = rows and asking.assistant.settings.show_rows
    if before and (found := problem["finding"]) and (sees_rows or not found["only_you"]):
        parts.append(_finding(found))
        if found["only_you"]:
            asking.show(ROWS)
    story, models = await _made(asking, problem, sources)
    parts += [story, await _tables(asking, problem, sources)]
    if problem["check_sql"]:
        parts.append(
            f"The check fails for each row that this finds:\n{problem['check_sql'].strip()}"
        )
    if sees_rows and problem["check_sql"]:
        parts.append(await _failing_rows(asking, problem["check_sql"], sources))
    path = f"problems/{quote(problem_id, safe='')}/changes"
    parts.append(
        await about_changes(asking, path, sources, "In the week before it began", when="before")
    )
    if since:
        parts.append(await about_changes(asking, path, sources, "Since it began", when="since"))
        parts.append(await _done(asking, problem["finding"]))
    return AboutProblem(problem, "\n\n".join(filter(None, parts)), sources, models)


def _loaded(table: Mapping[str, Any]) -> str:
    """When a table was last loaded. One that loads day by day has no load of the whole table."""
    if whole := table["last_materialization_at"]:
        return when(whole)
    parts = [load["timestamp"] for load in table["materializations"]]
    return f"{when(max(parts))}, a part of it" if parts else "at no time that phlo knows"


def _said_of(asking: Asking, problem: Mapping[str, Any]) -> str:
    """What is wrong, without an error that a setting keeps from the model."""
    lines = [f"The problem ({_KINDS[problem['kind']]} It began at {when(problem['began_at'])}.)"]
    if problem["kind"] != "load" or asking.assistant.settings.show_errors:
        lines += [problem["title"], problem["says"][:_LONGEST_WORDS]]
        if problem["kind"] == "load":
            asking.show(ERROR_TEXT)
    if problem["failed_rows"] is not None:
        of = f" of {problem['all_rows']}" if problem["all_rows"] is not None else ""
        lines.append(f"{problem['failed_rows']} rows{of} fail the check {problem['check']}.")
    if problem["times"]:
        times = problem["times"]
        lines.append(f"It failed in {times} loads in a row." if times > 1 else "One load found it.")
    if problem["due_at"]:
        loaded = when(problem["updated_at"]) or "no time that phlo knows"
        lines.append(f"It was due at {when(problem['due_at'])}, and was last loaded at {loaded}.")
    tables = problem["all_tables"]
    more = f" and {len(tables) - 30} more" if len(tables) > 30 else ""
    lines.append(f"Tables: {', '.join(tables[:30])}{more}.")
    if problem["ended_at"]:
        lines.append(
            f"It was over at {when(problem['ended_at'])}. {problem['solved'] or ''}".strip()
        )
    return "\n".join(line for line in lines if line)


def _people(problem: Mapping[str, Any]) -> str:
    lines = [
        f"- {note['by']['name']} at {when(note['at'])}: {note['text'][:_LONGEST_WORDS]}"
        for note in problem["all_notes"]
    ]
    return "\n".join(["What people wrote about it:", *lines]) if lines else ""


def _earlier(problem: Mapping[str, Any], sources: Sources) -> str:
    lines = []
    for one in problem["earlier"]:
        number = sources.add("problem", one["id"])
        said = [one["solved"] or "", *(note["text"] for note in one["notes"])]
        lines.append(
            f"- [{number}] from {when(one['began_at'])} to {when(one['ended_at']) or 'now'}: "
            + (" ".join(filter(None, said))[:_LONGEST_WORDS] or "nobody wrote what it was")
        )
    return "\n".join(["The same was wrong before:", *lines]) if lines else ""


def _finding(found: Mapping[str, Any]) -> str:
    rests = "".join(f"\n- {one['says']}" for one in found["evidence"])
    needs = f"\nOnly a person can say: {found['needs']}" if found["needs"] else ""
    why = f"\n{found['why']}" if found["why"] else ""
    return f"What was found at {when(found['at'])}: {found['headline']}{why}{rests}{needs}"


async def _made(asking: Asking, problem: Mapping[str, Any], sources: Sources) -> tuple[str, Models]:
    """The run that failed with the models in it, or the models of the tables."""
    if problem["kind"] == "load" and problem["run_id"]:
        try:
            _, text, models = await story_of(asking, problem["run_id"])
        except LookupRefused:
            pass
        else:
            return f"[{sources.add('run', problem['run_id'])}] Its latest run.\n{text}", models
    return await models_of(asking, problem["all_tables"][:_TABLES])


async def _tables(asking: Asking, problem: Mapping[str, Any], sources: Sources) -> str:
    """Its first tables, and when what they are built from was loaded."""
    parts = []
    for asset in problem["all_tables"][:_TABLES]:
        try:
            text = await about_table(asking, asset, with_sql=False)
            table = await asking.lookups.table(asset)
        except LookupRefused:
            continue
        lines = [f"[{sources.add('table', asset)}] {text}"]
        for key in table["dependencies"][:_INPUTS]:
            name = "/".join(key)
            try:
                loaded = _loaded(await asking.lookups.table(name))
            except LookupRefused:
                continue
            number = sources.add("table", name)
            lines.append(f"[{number}] {name}, which it reads, was last loaded: {loaded}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


async def _failing_rows(asking: Asking, sql: str, sources: Sources) -> str:
    try:
        rows = (await asking.lookups.rows_of(sql, _ROWS))["rows"]
    except LookupRefused:
        return ""
    if not rows:
        return "No row fails the check now."
    asking.show(ROWS)
    listed = "\n".join(str(row)[:1000] for row in rows)
    return f"[{sources.add('query', sql)}] A few of the rows that fail its check now:\n{listed}"


async def about_changes(
    asking: Asking, path: str, sources: Sources, title: str, **asked: Any
) -> str:
    """What people changed in the code, with the lines where the model may see code."""
    lines = asking.may.code and asking.assistant.settings.show_files
    try:
        found = (await asking.lookups.get(path, lines=lines, **asked))["items"]
    except LookupRefused:
        return ""
    if not found:
        return f"{title}, nobody changed the code of these tables."
    asking.show("recent changes to the code")
    said = [f"{title}, people changed this in the code:"]
    for number, one in enumerate(found[:_CHANGES]):
        said.append(
            f"- [{sources.add('change', one['commit'])}] {one['by']} at {when(one['at'])}, "
            f"{one['path']}: {one['about']}"
        )
        if one["lines"] and number < _CHANGES_WITH_LINES:
            asking.show(CODE)
            said.append(one["lines"])
    return "\n".join(said)


async def _done(asking: Asking, found: Mapping[str, Any] | None) -> str:
    """What became of the things that were offered about it."""
    if found is None or found["ask"] is None:
        return ""
    try:
        ask = await asking.lookups.get(f"assistant/asks/{found['ask']}")
    except LookupRefused:
        return ""
    offers = (ask["result"] or {}).get("offers", [])
    return "\n".join(offered(offer) for offer in offers if offer["kind"] in KINDS)


async def about_table(asking: Asking, asset: str, *, with_sql: bool = True) -> str:
    """Everything worth knowing of one table, for an answer in words."""
    table = await asking.lookups.table(asset)
    columns = "\n".join(
        f"  {item['name']} {item['type']}"
        + (f"  -- {item['description']}" if item["description"] else "")
        for item in table["columns"]
    )
    rows = table["row_count"]
    lines = [
        f"table {table['relation'] or table['id']}: {table['description'] or 'no description'}",
        columns,
        f"Domain: {table['domain'] or 'none'}. Owner: {table['owner'] or 'nobody'}. Last loaded: "
        f"{_loaded(table)}." + (f" Rows: {rows}." if rows is not None else ""),
        f"Built from: {', '.join('/'.join(key) for key in table['dependencies']) or 'no other table'}.",
        f"Read directly by: {', '.join(item['id'] for item in table['downstream']) or 'no other table'}.",
    ]
    if with_sql and (sql := await asking.lookups.model_sql(asset)):
        asking.show("the SQL of the models")
        lines.append(f"The SQL that makes it:\n{sql[:6000]}")
    return "\n".join(lines)


__all__ = ["AboutProblem", "Sources", "about_changes", "about_problem", "about_table"]
