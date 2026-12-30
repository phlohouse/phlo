"""Why a run failed, in more words than its error has, and what would put it right."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from sqlglot import parse_one
from sqlglot.errors import SqlglotError

from phlo_api.assistant.asking import (
    ERROR_TEXT,
    LOG_LINES,
    TEXT,
    Asking,
    answer_shape,
    many,
    when,
)
from phlo_api.assistant.lookups import LookupRefused, Lookups
from phlo_api.assistant.schema_text import KnownTable, known_tables
from phlo_api.assistant.sql import missing_columns

_MOST_SQL = 10_000
_MOST_LINES = 40
_PARENTS = 5
_NEIGHBOURS = 6
_IN_THE_RUN = 8
_TRIES = 2
# What these errors are about is the name of a column or a table, and never a value.
_NAMES = {"column", "table"}
_NAME = re.compile(r"[\w.]+")
EDITS = many(answer_shape(model=TEXT, find=TEXT, replace=TEXT))
_SHAPE = answer_shape(
    cause=TEXT,
    fix=TEXT,
    edits=EDITS,
)
HOW_TO_EDIT = """In "edits", put the changes to the models' SQL that would put it right, or nothing when the SQL is \
not what is wrong. "model" is the name of the model. "find" is a piece of its SQL copied exactly, \
long enough to be there only once, and "replace" is what to put there. Change as little as you can. \
Keep the names of the columns that a model gives, because others read them: write "new as old". \
When other models have the same mistake, change them too."""
_TASK = (
    """You help people find out why a data load failed. Write for someone who knows the data \
and little about programming. Use only what you are shown, and say "most likely" when you infer.
In "cause", say what went wrong in at most three short sentences. Do not repeat the error text.
In "fix", say what to do about it in at most three short sentences.
"""
    + HOW_TO_EDIT
)


@dataclass
class Models:
    """The SQL of a run's models, held against what each of them reads."""

    dialect: str = ""
    tables: list[KnownTable] = field(default_factory=list)
    # Each model that may be changed, with the table that it makes.
    source: dict[str, dict[str, Any]] = field(default_factory=dict)
    makes: dict[str, str] = field(default_factory=dict)
    # A column was missing in the run, and none is now.
    put_right: bool = False

    def wrong(self, fixes: Mapping[str, str]) -> dict[str, list[str]]:
        """Which models ask for a column that is not there, once these fixes are in."""
        sql = {name: fixes.get(name, model["sql"]) for name, model in self.source.items()}
        # A table still has its old columns until the run that failed has gone through.
        gives = {
            self.makes[name].lower(): names
            for name, text in sql.items()
            if name in self.makes and (names := self.gives(text))
        }
        tables = [
            replace(table, columns={column: table.columns.get(column, "") for column in names})
            if (names := gives.get(table.name.lower()))
            else table
            for table in self.tables
        ]
        found = {name: missing_columns(text, self.dialect, tables) for name, text in sql.items()}
        return {name: missing for name, missing in found.items() if missing}

    def gives(self, sql: str) -> list[str]:
        """The columns that a model's table gets, or none when its SQL does not name them."""
        try:
            names = getattr(parse_one(sql, read=self.dialect), "named_selects", [])
        except SqlglotError:
            return []
        return [] if "*" in names else list(names)


async def story_of(asking: Asking, run: str) -> tuple[dict[str, Any], str, Models]:
    """A run in words for the model, with the SQL of the models that may be to blame."""
    lookups, settings = asking.lookups, asking.assistant.settings
    story = await lookups.get(f"runs/{run}/story")
    reason = story["reason"]
    partition = story["run"]["partition"]
    lines = [
        f"The run was asked for at {when(story['run']['created_at'])}"
        + (f", loads {partition}," if partition else "")
        + f" and is {story['run']['state']}."
    ]
    for table in story["tables"][:20]:
        stages = ", ".join(f"{item['name']} {item['state']}" for item in table["stages"])
        lines.append(
            f"- {table['asset_id']}: {table['state']}" + (f" ({stages})" if stages else "")
        )
    asking.show("which tables it loads and how far each got")
    if story["last_worked_at"]:
        lines.append(f"It last worked at {when(story['last_worked_at'])}.")
    if reason and settings.show_errors:
        asking.show(ERROR_TEXT)
        where = f" in {reason['file']}, line {reason['line']}" if reason["file"] else ""
        lines.append(f"The error{where}:\n{reason['title']}\n{reason['detail'][:3000]}")
        lines += [f"phlo guesses: {guess}" for guess in story["probably"]]
    elif reason and reason["kind"] in _NAMES:
        asking.show("what is missing")
        lines.append(f"{reason['title']}.")
    elif reason:
        lines.append("What the error says is not shown to you.")
    if settings.show_logs and (
        written := await _lines(lookups, run, with_error=settings.show_errors)
    ):
        asking.show(LOG_LINES)
        lines.append(f"The log around it:\n{written}")
    models = Models()
    failed = [table["asset_id"] for table in story["tables"] if table["state"] == "failed"]
    named = reason and (settings.show_errors or reason["kind"] in _NAMES)
    subject = reason["subject"] if reason and named else None
    for asset in failed[:2]:
        lines.append(await _around(asking, asset, subject, models.source))
    # One table can fail over the SQL of another, which then did not get a turn.
    for table in story["tables"][:_IN_THE_RUN]:
        if table["state"] == "held" and table["asset_id"] not in models.source:
            lines.append(await _model(asking, table["asset_id"], models.source))
    if missing := await _held_against_tables(asking, models):
        lines.append(_said(missing))
    elif models.tables and reason and reason["kind"] == "column":
        models.put_right = True
        lines.append(
            "phlo compared the SQL as it is now with the tables it reads, and each column is "
            "there. So someone most likely put this right after the run, and it can run again."
        )
    return story, "\n\n".join(line for line in lines if line), models


async def _held_against_tables(asking: Asking, models: Models) -> dict[str, list[str]]:
    """What phlo finds wrong with the models by itself, from names alone."""
    if not models.source:
        return {}
    try:
        models.dialect = (await asking.lookups.engine())["sql_dialect"]
        models.tables = await known_tables(asking.lookups)
        for asset in models.source:
            models.makes[asset] = (await asking.lookups.table(asset))["relation"] or asset
    except LookupRefused:
        return {}
    return models.wrong({})


def _said(missing: Mapping[str, Sequence[str]]) -> str:
    return "phlo compared the SQL with the tables it reads, and this is certain:\n" + "\n".join(
        f"- In the model {name}: {' '.join(why)}" for name, why in missing.items()
    )


async def explain_failure(asking: Asking) -> dict[str, Any]:
    """The likely cause, what to do, and the changes to the models that would do it."""
    await asking.doing("Reading what happened")
    _, text, models = await story_of(asking, asking.given["run_id"])
    await asking.doing("Working out why")
    answer, fixes = await with_fixes(asking, _TASK, text, _SHAPE, models)
    return {
        "cause": " ".join(str(answer["cause"]).split()),
        "fix": " ".join(str(answer["fix"]).split()),
        "fixes": [
            {"model": name, "path": models.source[name]["path"], "sql": sql}
            for name, sql in fixes.items()
        ],
    }


async def with_fixes(
    asking: Asking, task: str, text: str, shape: Mapping[str, Any], models: Models
) -> tuple[dict[str, Any], dict[str, str]]:
    """An answer whose ``edits`` change the models, and the new SQL of each.

    A change that leaves a missing column missing is sent back once, and then left out.
    """
    before = models.wrong({})
    ask, answer, fixes = text, {}, {}
    for left in reversed(range(_TRIES)):
        answer = await asking.ask_for(task, ask, shape)
        fixes = {} if models.put_right else _edited(answer["edits"], models.source)
        wrong = models.wrong(fixes)
        for name in before.keys() & fixes.keys() - wrong.keys():
            now = models.gives(fixes[name])
            if lost := [one for one in models.gives(models.source[name]["sql"]) if one not in now]:
                wrong[name] = [
                    f"It no longer gives {', '.join(lost)}, which others read. "
                    f'Keep the name with "as {lost[0]}".'
                ]
        if not wrong or not fixes:
            break
        # A change that leaves the mistake in place helps nobody.
        fixes = {}
        if left:
            await asking.doing("Checking the change")
            ask = (
                f"{text}\n\nYou suggested these edits: {answer['edits']}\n"
                f"With them, this is still wrong:\n{_said(wrong)}\nAnswer again, with edits that "
                "put it right."
            )
    return answer, fixes


async def models_of(asking: Asking, assets: Sequence[str]) -> tuple[str, Models]:
    """The SQL that makes these tables, in words, and held against what it reads."""
    models = Models()
    lines = [await _model(asking, asset, models.source) for asset in assets]
    if missing := await _held_against_tables(asking, models):
        lines.append(_said(missing))
    return "\n\n".join(line for line in lines if line), models


def _edited(edits: Any, models: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """The SQL of each model with the edits in it, without the edits that do not fit."""
    fixes: dict[str, str] = {}
    for edit in edits if isinstance(edits, list) else ():
        if not isinstance(edit, Mapping):
            continue
        name = _model_called(str(edit.get("model")), models)
        find, put = str(edit.get("find") or ""), str(edit.get("replace") or "")
        if name is None or not find.strip() or find == put:
            continue
        sql = fixes.get(name, models[name]["sql"])
        if sql.count(find) == 1:
            fixes[name] = sql.replace(find, put)
        elif _NAME.fullmatch(find) and _NAME.fullmatch(put):
            # The name of a column, which is wrong wherever it stands.
            changed = re.sub(rf"(?<![\w.]){re.escape(find)}(?![\w.])", put, sql)
            if changed != sql:
                fixes[name] = changed
    return fixes


async def _around(
    asking: Asking, asset: str, subject: str | None, models: dict[str, dict[str, Any]]
) -> str:
    """The SQL of a table that failed, what it reads, and who else reads the same."""
    lookups = asking.lookups
    try:
        table = await lookups.table(asset)
    except LookupRefused:
        return f"The project has no {asset} any more."
    parts = [await _model(asking, asset, models)]
    beside: list[str] = []
    for key in table["dependencies"][:_PARENTS]:
        try:
            parent = await lookups.table("/".join(key))
        except LookupRefused:
            continue
        columns = ", ".join(f"{item['name']} {item['type']}" for item in parent["columns"])
        parts.append(f"It reads {parent['relation'] or parent['id']}, which now has: {columns}")
        asking.show("the columns of the tables it reads")
        beside += [item["id"] for item in parent["downstream"] if item["id"] != asset]
    if subject:
        for other in dict.fromkeys(beside[: 3 * _NEIGHBOURS]):
            sql = await lookups.model_sql(other)
            if sql and subject.lower() in sql.lower() and len(models) <= _NEIGHBOURS:
                parts.append(await _model(asking, other, models))
    return "\n\n".join(part for part in parts if part)


async def _model(asking: Asking, asset: str, models: dict[str, dict[str, Any]]) -> str:
    try:
        source = await asking.lookups.get(f"transform/models/{asset}/source")
    except LookupRefused:
        return f"{asset} is not made by a model with SQL."
    asking.show("the SQL of the models")
    if source["fixed_because"] is None:
        models[asset] = source
    return f"The model {asset}:\n{source['sql'][:_MOST_SQL]}"


async def _lines(lookups: Lookups, run: str, *, with_error: bool) -> str:
    """The log around the first error, or only what came before it."""
    page = await lookups.get(f"runs/{run}/lines", level="problems", limit=1)
    first = page["first_error"]
    if first is None:
        return ""
    near = await lookups.get(
        f"runs/{run}/lines", after=max(first - _MOST_LINES // 2, 0), limit=_MOST_LINES
    )
    items = near["items"]
    if not with_error:
        # Warnings are left out too: a load that tries again warns with the same error.
        items = [line for line in items if line["number"] < first and line["level"] != "warning"]
    return "\n".join(
        f"{line['level']}, {line['source']}: {line['text'][:500]}"
        if line["source"]
        else f"{line['level']}: {line['text'][:500]}"
        for line in items
    )


def _model_called(name: str, models: Mapping[str, Any]) -> str | None:
    short: Sequence[str] = [key for key in models if key.split("/")[-1] == name.split(".")[-1]]
    return name if name in models else (short[0] if len(short) == 1 else None)


__all__ = [
    "EDITS",
    "HOW_TO_EDIT",
    "Models",
    "explain_failure",
    "models_of",
    "story_of",
    "with_fixes",
]
