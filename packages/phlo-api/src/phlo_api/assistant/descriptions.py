"""Drafts of what tables, columns, semantic models and metrics are."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from typing import Any

from phlo_api.assistant.asking import ROWS, TEXT, Asking, answer_shape, many
from phlo_api.assistant.lookups import LookupRefused
from phlo_api.assistant.schema_text import known_tables, semantic_layer

# A small model loses count when it has to describe more at once.
_AT_ONCE = 15
_MOST_SQL = 12_000
_PARENTS = 4
_ROWS = 5
_TASK = """You write short descriptions of data for the people who use it.
Say in plain words what one value means, not that it is a column and not its type. \
One sentence of at most 20 words. No "This column". Use only what you can see here.
When the names and the SQL do not say what something means, still write your best guess in "text", \
and put in "unsure" the one thing that a person should check, as a short sentence. \
Otherwise leave "unsure" empty."""
_COLUMN = answer_shape(name=TEXT, text=TEXT, unsure=TEXT)


async def describe_table(asking: Asking) -> dict[str, Any]:
    """Drafts for a table and its columns, a few at a time."""
    given, lookups = asking.given, asking.lookups
    await asking.doing("Looking at the table")
    table = await lookups.table(given["asset_id"])
    names = {name.lower() for name in given.get("columns") or ()}
    wanted = [
        column
        for column in columns_of_people(table)
        if (column["name"].lower() in names if names else not column["description"])
    ]
    result: dict[str, Any] = {"description": None, "columns": [], "of": len(wanted)}
    async for doing in drafting(asking, table, wanted, result, whole=bool(given.get("table"))):
        await asking.so_far(result)
        await asking.doing(doing)
    return result


def columns_of_people(table: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The columns that phlo and its tools did not add for themselves."""
    return [
        column for column in table["columns"] if not column["name"].startswith(("_dlt_", "_phlo_"))
    ]


async def drafting(
    asking: Asking,
    table: dict[str, Any],
    wanted: Sequence[dict[str, Any]],
    result: dict[str, Any],
    *,
    whole: bool,
) -> AsyncIterator[str]:
    """Put drafts for a table in ``result``, a few at a time, and say what comes next."""
    about = await _about(asking, table)
    if whole:
        yield "Drafting what the table is"
        answer = await asking.ask_for(
            _TASK,
            f"{about}\n\nDescribe the table {_name(table)} as a whole: what one row is, "
            "and what it is for.",
            answer_shape(text=TEXT, unsure=TEXT),
        )
        result["description"] = _draft(answer)
    for first in range(0, len(wanted), _AT_ONCE):
        batch = wanted[first : first + _AT_ONCE]
        yield f"Drafting {first + 1} to {first + len(batch)} of {len(wanted)} columns"
        listed = "\n".join(f"- {column['name']} ({column['type']})" for column in batch)
        answer = await asking.ask_for(
            _TASK,
            f"{about}\n\nDescribe each of these columns of {_name(table)}, in this order:\n{listed}",
            answer_shape(columns=many(_COLUMN)),
        )
        found = _by_name(answer["columns"])
        result["columns"] += [
            {"name": column["name"], **draft}
            for column in batch
            if (draft := found.get(column["name"].lower())) is not None and draft["text"]
        ]


async def describe_metrics(asking: Asking) -> dict[str, Any]:
    """Drafts for the semantic models, their parts and the metrics that have no words yet."""
    # Whether the person may see them at all.
    await asking.lookups.get("semantic")
    layer = semantic_layer()
    types = {table.name.lower(): table.columns for table in await known_tables(asking.lookups)}
    parts = _without_words(layer.to_dict(), types) if layer else []
    result: dict[str, Any] = {"items": [], "of": len(parts)}
    asking.show("names", "types", "how the metrics are counted")
    for first in range(0, len(parts), _AT_ONCE):
        batch = parts[first : first + _AT_ONCE]
        await asking.doing(f"Drafting {first + 1} to {first + len(batch)} of {len(parts)}")
        listed = "\n".join(
            f"- {number}: {part['how']}" for number, part in enumerate(batch, start=1)
        )
        answer = await asking.ask_for(
            _TASK,
            f"These are parts of the project's metrics:\n{listed}\n\n"
            f'Describe each of the {len(batch)}, in this order. Put only its number in "name".',
            answer_shape(columns=many(_COLUMN)),
        )
        result["items"] += [
            {"part": part["part"], "model": part["model"], "name": part["name"], **draft}
            for part, draft in _in_order(batch, answer["columns"])
            if draft["text"]
        ]
        await asking.so_far(result)
    return result


async def _about(asking: Asking, table: dict[str, Any]) -> str:
    """Everything the model may know about a table."""
    lookups = asking.lookups
    asking.show("names", "types")
    lines = [_columns(table)]
    sql = await lookups.model_sql(table["id"])
    if sql:
        asking.show("the model’s SQL")
        lines.append(f"The SQL that makes it:\n{sql[:_MOST_SQL]}")
    for key in table["dependencies"][:_PARENTS]:
        try:
            lines.append("It is made from:\n" + _columns(await lookups.table("/".join(key))))
        except LookupRefused:
            continue
    if feeds := [item["id"] for item in table["downstream"][:20]]:
        lines.append(f"These are made from it: {', '.join(feeds)}")
    if asking.assistant.settings.show_rows and (rows := await _rows(asking, table["id"])):
        lines.append(rows)
    return "\n\n".join(lines)


async def _rows(asking: Asking, asset: str) -> str:
    try:
        preview = await asking.lookups.get(f"assets/{asset}/preview", limit=_ROWS)
    except LookupRefused:
        return ""
    rows = preview.get("rows") or []
    if not rows:
        return ""
    asking.show(ROWS)
    return "A few of its rows:\n" + "\n".join(str(row)[:1000] for row in rows[:_ROWS])


def _columns(table: dict[str, Any]) -> str:
    said = f": {table['description']}" if table["description"] else ""
    lines = [
        f"  {column['name']} {column['type']}"
        + (f"  -- {column['description']}" if column["description"] else "")
        for column in table["columns"]
    ]
    return "\n".join([f"table {_name(table)}{said}", *lines])


def _name(table: dict[str, Any]) -> str:
    return table["relation"] or table["id"]


def _draft(answer: dict[str, Any]) -> dict[str, str]:
    return {
        "text": " ".join(str(answer.get("text") or "").split()),
        "unsure": " ".join(str(answer.get("unsure") or "").split()),
    }


def _by_name(items: Any) -> dict[str, dict[str, str]]:
    listed: Iterable[Any] = items if isinstance(items, list) else ()
    return {
        str(item.get("name")).lower().strip(): _draft(item)
        for item in listed
        if isinstance(item, dict)
    }


def _in_order(
    parts: Sequence[dict[str, Any]], items: Any
) -> Iterable[tuple[dict[str, Any], dict[str, str]]]:
    """Each part with its draft, also when a small model put the part's name for its number."""
    found = _by_name(items)
    for number, part in enumerate(parts, start=1):
        for key in (str(number), f"{number}: {part['name']}".lower()):
            if key in found:
                yield part, found[key]
                break
        else:
            alike = [other for other in parts if other["name"] == part["name"]]
            # Two parts can share a name, and then only the number tells which was meant.
            if len(alike) == 1 and part["name"].lower() in found:
                yield part, found[part["name"].lower()]


def _without_words(
    layer: dict[str, Any], types: Mapping[str, Mapping[str, str]]
) -> list[dict[str, Any]]:
    """What has no description, with how it is made. ``types`` has the columns of each table."""
    found: list[dict[str, Any]] = []

    def add(part: str, item: dict[str, Any], model: str | None, how: str) -> None:
        if not item.get("description"):
            found.append({"part": part, "model": model, "name": item["name"], "how": how})

    for model in layer["models"]:
        name = model["name"]
        columns = {key.lower(): kind for key, kind in types.get(model["table"].lower(), {}).items()}
        add(
            "model",
            model,
            None,
            f"the semantic model {name}, one row of the table {model['table']}",
        )
        for entity in model.get("entities", ()):
            key = entity.get("expr", entity["name"])
            add("entity", entity, name, f"{entity['name']}, what {key} in {name} stands for")
        for dimension in model.get("dimensions", ()):
            source = dimension.get("expr", dimension["name"])
            # A column called "returned" is a date in one table, and yes or no in another.
            kind = f" ({columns[source.lower()]})" if source.lower() in columns else ""
            how = f"{dimension['name']}, a way to split {name}, from {source}{kind}"
            add("dimension", dimension, name, how)
        for measure in model.get("measures", ()):
            how = f"{measure['name']}, the {measure['agg']} of {measure.get('expr', measure['name'])} in {name}"
            add("measure", measure, name, how)
    for metric in layer["metrics"]:
        add("metric", metric, None, f"the metric {metric['name']}, {_counted(metric)}")
    return found


def _counted(metric: dict[str, Any]) -> str:
    kinds: Sequence[str] = ("measure", "numerator", "denominator", "expr", "filter")
    said = [
        f"{key} {value['name'] if isinstance(value, dict) else value}"
        for key in kinds
        if (value := metric.get(key))
    ]
    return ", ".join(said)


__all__ = ["columns_of_people", "describe_metrics", "describe_table", "drafting"]
