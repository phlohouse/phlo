"""Flo: what the model gets to see, what is done with its answers, and who may ask."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from phlo.asks import AskStore
from phlo.assistant import Answerer, Assistant
from phlo.capabilities import ModelProviderSpec, clear_capabilities, register_capability
from phlo.capabilities.model_providers import (
    ModelAnswer,
    ModelEndpoint,
    ModelQuestion,
    ModelTurn,
    ModelUnavailable,
    OnWords,
    ToolCall,
    WebPage,
)
from phlo.changes import records
from phlo.cli.commands.services.tools import Offered
from phlo.config_schema import AssistantConfig
from phlo.hostjobs import store as hostjobs
from phlo.semantic import SemanticLayer
from phlo.semantic.definitions import Metric, SemanticModel
from security_test_support import (
    _regulated_api_boundary,  # noqa: F401  # reason: a fixture
    authenticated_client,
    client_that_stays,
)

from phlo_api.actions import commands, kept, requests
from phlo_api.actions.catalogue import call_of, the_action
from phlo_api.actions.requests import target_of, title_of
from phlo_api.api import operation_controls, v1_assistant
from phlo_api.api.v1_changes import NewChange
from phlo_api.assistant import (
    chat,
    failures,
    installs,
    metric_ideas,
    model_ideas,
    pages,
    phlo_itself,
    restarts,
    sql,
    tidying,
    work,
)
from phlo_api.assistant import descriptions as drafts
from phlo_api.assistant import project as project_tools
from phlo_api.assistant.abilities import Abilities
from phlo_api.assistant.asking import (
    CODE,
    FILE_DATA,
    ROWS,
    WEB,
    Asking,
    Stopped,
    read_object,
    read_sql,
)
from phlo_api.assistant.failures import explain_failure
from phlo_api.assistant.lookups import LookupRefused
from phlo_api.assistant.schema_text import KnownTable, metrics_text, pick_tables
from phlo_api.errors import ForbiddenError, PhloApiError
from phlo_api.main import app

SALES = KnownTable(
    "gold.daily_sales",
    {"sold_on": "DATE", "city": "VARCHAR", "revenue": "DECIMAL"},
    "Sales for each day and city.",
    {"revenue": "What customers paid."},
)
ORDERS = KnownTable("silver.orders", {"id": "BIGINT", "city": "VARCHAR"})
# What a model says, what it looks up, or both.
Reply = str | tuple[ToolCall, ...] | ModelTurn | ModelAnswer | Exception


@dataclass
class Model:
    """A model that answers what a test tells it to, and remembers what it was asked."""

    replies: list[Reply] = field(default_factory=list)
    asked: list[ModelQuestion] = field(default_factory=list)
    counts: bool = True
    title: str = "Stand-in"
    address: str | None = None
    needs_key: bool = False
    # Where each question went, with the key that went along.
    went: list[tuple[str, str | None]] = field(default_factory=list)

    async def models(self, endpoint: ModelEndpoint) -> list[str]:
        return ["one", "two"]

    async def ask(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        # The caller goes on writing in its list of turns.
        self.asked.append(replace(question, turns=list(question.turns)))
        self.went.append((endpoint.address, endpoint.key))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, tuple):
            return ModelAnswer(ModelTurn("model", "", reply), read=10, wrote=1)
        if isinstance(reply, ModelAnswer):
            await on_text(reply.turn.text)
            return reply
        if isinstance(reply, ModelTurn):
            # Models often start with an empty line or two.
            for piece in ("\n", reply.text):
                await on_text(piece)
            return ModelAnswer(reply, read=10, wrote=1)
        await on_text(reply)
        read, wrote = (100, 10) if self.counts else (None, None)
        return ModelAnswer(ModelTurn("model", reply), read=read, wrote=wrote)

    @property
    def seen(self) -> str:
        """Everything that went to it."""
        return "\n".join(
            [
                text
                for item in self.asked
                for text in (item.task, *(turn.text for turn in item.turns))
            ]
        )


@dataclass
class Hosted:
    """A company's model. It answers through a stand-in that a test already has."""

    held: Model
    title: str = "Hosted"
    address: str | None = "https://hosted/v1"
    needs_key: bool = False

    async def models(self, endpoint: ModelEndpoint) -> list[str]:
        return ["talker"]

    async def ask(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        return await self.held.ask(endpoint, question, on_text)

    async def read_web(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        self.held.asked.append(question)
        return ModelAnswer(ModelTurn("model", "It pages by `skip`."), read=1, wrote=1)


ACTIONS = [
    {"name": name, "title": title, "area": "Tables", "looks": looks, "level": level}
    for name, title, looks, level in (
        ("asset_run", "Build a table", False, "ask"),
        ("moves.go", "Move to another stack", False, "never"),
        ("asset_runs", "List the runs of a table", True, "auto"),
    )
]


@pytest.fixture(autouse=True)
def _commands(monkeypatch: pytest.MonkeyPatch) -> None:
    known = [
        {"command": "phlo backup create", "does": "Back up.", "takes": ["--json"]},
        {"command": "phlo backup list", "does": "List the backups.", "takes": []},
        {"command": "phlo status", "does": "Show what runs.", "takes": []},
    ]
    monkeypatch.setattr(commands, "_known", known)


@dataclass
class Looks:
    """What the API would answer, by path."""

    answers: dict[str, Any] = field(default_factory=dict)
    # What the query engine says about SQL that has one of these in it.
    refuses: dict[str, str] = field(default_factory=dict)
    # The requests that now wait for a person.
    asked_for: list[dict[str, Any]] = field(default_factory=list)
    env: str = "dev"

    async def get(self, path: str, /, **asked: Any) -> Any:
        if path in {"actions/project_file_write", "actions/command_run"}:
            return {"takes": {}}
        if path == "actions":
            return {"items": ACTIONS}
        if path not in self.answers:
            raise LookupRefused(f"There is no {path}.")
        return self.answers[path]

    async def post(self, path: str, body: Mapping[str, Any]) -> Any:
        """A request that an agent makes, checked as the API checks it and then remembered."""
        assert path == "action-requests"
        steps = []
        for number, step in enumerate(body["steps"], 1):
            action, given = the_action(app, step["action"]), step["arguments"]
            try:
                call_of(action, given, key="k")
            except PhloApiError as exc:
                raise LookupRefused(exc.message) from exc
            about = {"title": title_of(action, given), "target": target_of(action, given)}
            steps.append({"number": number, **about})
        if not body.get("check"):
            self.asked_for.append(dict(body))
        number = f"{len(self.asked_for):032}"
        title = body["title"] or steps[0]["title"]
        return {"id": number, "title": title, "steps": steps, "by_itself": False}

    async def table(self, asset: str) -> dict[str, Any]:
        return await self.get(f"assets/{asset}")

    async def model_sql(self, asset: str) -> str | None:
        found = self.answers.get(f"transform/models/{asset}/source")
        return found["sql"] if found else None

    async def engine(self) -> dict[str, Any]:
        return {"display_name": "DuckDB", "sql_dialect": "duckdb", "can_explain": True}

    async def explain(self, text: str) -> str | None:
        return next((why for part, why in self.refuses.items() if part in text), None)


def _table(name: str, columns: Mapping[str, str | None], **more: Any) -> dict[str, Any]:
    return {
        "id": name.split(".")[-1],
        "relation": name,
        "description": None,
        "columns": [
            {"name": column, "type": "VARCHAR", "description": said}
            for column, said in columns.items()
        ],
        "dependencies": [],
        "downstream": [],
        "owner": None,
        "domain": "Shop",
        "last_materialization_at": None,
        "materializations": [],
        "row_count": None,
        **more,
    }


def _tool(name: str, *, added: bool = False, no_use: str | None = None) -> Offered:
    names = frozenset({name, name.title().casefold()})
    return Offered(name, names, name.title(), f"Makes {name}.", None, added, no_use)


TOOLS = [
    _tool("reports"),
    _tool("notebooks", added=True),
    _tool("superset", no_use="It needs Docker."),
]


@pytest.fixture
def ask(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict[str, Any]]:
    """Runs one job against a stand-in, and gives what the page would get."""

    async def tables(_: Any) -> list[KnownTable]:
        return [SALES, ORDERS]

    for module in (sql, model_ideas, metric_ideas, chat, failures):
        monkeypatch.setattr(module, "known_tables", tables)
    for module in (phlo_itself, installs):
        monkeypatch.setattr(module, "offered", lambda _: TOOLS)

    def run(
        job: Callable[[Asking], Any], model: Model, looks: Looks | None = None, **given: Any
    ) -> dict[str, Any]:
        settings = AssistantConfig(enabled=True, model="writer", **given.pop("settings", {}))
        may = given.pop("may", Abilities())
        store = AskStore(tmp_path)
        ask_id = store.begin(
            env="dev",
            kind="chat",
            person="ada",
            role=None,
            chat=None,
            given=given,
            provider="own",
            model="words",
        )
        asking = Asking(
            id=ask_id,
            assistant=Assistant(
                settings,
                Answerer("own", model, ModelEndpoint("http://model/v1"), "writer"),
                Answerer("hosted", model, ModelEndpoint("http://chat/v1"), "talker"),
            ),
            lookups=looks or Looks(),  # ty: ignore[invalid-argument-type]  # reason: a stand-in for the API
            store=store,
            given=given,
            person="ada",
            today="Friday 25 December 2026",
            may=may,
        )
        result = asyncio.run(job(asking))
        return {**result, "shown": asking.shown, "said": asking.said}

    return run


# -- reading answers -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Counts it.\n```sql\nselect 1;\n```", ("select 1", "Counts it.")),
        ("```\nselect 1\n```\nDone.", ("select 1", "Done.")),
        ("```sql\nselect 1", ("select 1", "")),
        (
            "Here:\nwith a as (select 1) select * from a",
            ("with a as (select 1) select * from a", "Here:"),
        ),
        ("I cannot do that.", ("", "I cannot do that.")),
    ],
)
def test_sql_is_found_in_what_a_model_writes(text: str, found: tuple[str, str]) -> None:
    assert read_sql(text) == found


def test_a_model_that_goes_on_is_stopped(ask: Callable[..., Any]) -> None:
    class Rambling(Model):
        async def ask(self, _: Any, question: ModelQuestion, on_text: OnWords) -> ModelAnswer:
            for piece in (
                "Sales",
                ".\n```sql\nselect 1",
                "\n``",
                "`",
                "\nWait, that is",
                " wrong.",
            ):
                await on_text(piece)
            raise AssertionError("It went on.")

    found = ask(sql.write_sql, Rambling(), text="One")
    assert (found["sql"], found["note"]) == ("select 1", "Sales.")


def test_an_object_is_found_in_what_a_model_writes() -> None:
    assert read_object('Sure! {"a": "two\nlines"} Good luck.') == {"a": "two\nlines"}
    assert read_object("[1]") is None
    assert read_object('{"a": ') is None


# -- SQL -----------------------------------------------------------------------------------


def test_sql_comes_from_the_writer_and_is_checked(ask: Callable[..., Any]) -> None:
    model = Model(
        [
            "Sales.\n```sql\nselect city, sum(revenue) as sold from gold.daily_sales group by city\n```"
        ]
    )
    found = ask(sql.write_sql, model, text="Sales per city")
    assert found["note"] == "Sales."
    assert found["problem"] is None
    assert found["tables"] == ["gold.daily_sales"]
    assert model.asked[0].model == "writer"
    assert "Today is" not in model.seen
    assert "revenue DECIMAL  -- What customers paid." in model.seen


def test_sql_that_the_engine_refuses_is_written_again(ask: Callable[..., Any]) -> None:
    wrong = "```sql\nselect town from gold.daily_sales\n```"
    model = Model([wrong, "Cities.\n```sql\nselect city from gold.daily_sales\n```"])
    found = ask(sql.write_sql, model, Looks(refuses={"town": "no such column"}), text="Cities")
    assert (found["sql"], found["problem"]) == ("select city from gold.daily_sales", None)
    # A small model finds the right name when it is told what there is.
    told = model.asked[1].turns[-1].text
    assert "There is no town there. gold.daily_sales has only: sold_on, city, revenue." in told


def test_a_question_about_now_comes_with_the_date(ask: Callable[..., Any]) -> None:
    model = Model(["```sql\nselect city from gold.daily_sales\n```"])
    ask(sql.write_sql, model, text="Cities that sold last week")
    assert "Today is Friday 25 December 2026." in model.seen
    # A model that hears the date for no reason answers for that day only.
    model = Model(["```sql\nselect city from gold.daily_sales\n```"])
    ask(sql.write_sql, model, text="Revenue per city", sql="select * from gold.daily_sales limit 9")
    assert "Today is" not in model.seen
    assert "gold.daily_sales has city, revenue by itself" in model.seen


def test_dates_and_limits_that_nobody_asked_for_go(ask: Callable[..., Any]) -> None:
    adds = "```sql\nselect city from gold.daily_sales where sold_on >= '2023-01-01' limit 10\n```"
    model = Model([adds, "```sql\nselect city from gold.daily_sales\n```"])
    found = ask(sql.write_sql, model, text="Revenue per city")
    told = model.asked[1].turns[-1].text
    assert "It keeps only some dates, by 2023-01-01. Nobody asked for that." in told
    assert "It stops after 10 rows. Nobody asked for that." in told
    assert found["sql"] == "select city from gold.daily_sales"
    # What the question speaks of, or what was there before, can stay.
    for given in (
        {"text": "The top cities since January"},
        {"text": "Only York", "sql": "select * from x where a > '2023-01-01' limit 5"},
    ):
        ask(sql.write_sql, model := Model([adds]), **given)
        assert len(model.asked) == 1


def test_sql_that_stays_wrong_says_so(ask: Callable[..., Any]) -> None:
    model = Model(["```sql\nselect town from gold.daily_sales\n```"] * 3)
    found = ask(sql.write_sql, model, Looks(refuses={"town": "no such column"}), text="Cities")
    assert found["problem"] == "no such column"


@pytest.mark.parametrize(
    ("join", "repeats"),
    [
        ("p.id = s.product_id", False),
        ("s.category = p.category", True),
        ("s.category = p.category and s.product_id = p.id", False),
        # Nobody said what is different in each row of either.
        ("s.category = o.category", False),
    ],
)
def test_a_join_that_counts_rows_twice(join: str, repeats: bool) -> None:
    query = f"select 1 from gold.sales s, gold.products p, gold.other o where {join}"
    found = sql.repeated_rows(query, "duckdb", {"gold.products": "id"})
    assert bool(found) is repeats
    if repeats:
        assert "because gold.products has one row for each id." in found[0]


def test_the_model_hears_of_one_table_that_has_it_all() -> None:
    from phlo_api.assistant.schema_text import has_it_all

    assert has_it_all([ORDERS, SALES], "Revenue per city, highest first") == (
        "gold.daily_sales has city, revenue by itself, so you may need no other table."
    )
    assert has_it_all([ORDERS, SALES], "Which id is in which city and revenue?") == ""
    assert has_it_all([ORDERS, SALES], "Hello") == ""


@pytest.mark.parametrize("text", ["drop table gold.daily_sales", "select 1; select 2"])
def test_only_one_query_that_reads(ask: Callable[..., Any], text: str) -> None:
    found = ask(sql.write_sql, Model([f"```sql\n{text}\n```"] * 3), text="Do it")
    assert found["problem"] == "It has to be one query that only reads."


def test_an_error_goes_out_only_when_it_may(ask: Callable[..., Any]) -> None:
    fixed = "Fixed.\n```sql\nselect city from gold.daily_sales\n```"
    given = {"sql": "select cty from gold.daily_sales", "error": "bad value 'Ada'"}
    kept, sent = Model([fixed]), Model([fixed])
    assert "the error text" not in ask(sql.fix_sql, kept, **given)["shown"]
    assert "Ada" not in kept.seen
    found = ask(sql.fix_sql, sent, **given, settings={"show_errors": True})
    assert "the error text" in found["shown"]
    assert "Ada" in sent.seen


def test_the_tables_a_question_is_about() -> None:
    many = [KnownTable(f"raw.t{number}", {"id": "INT"}) for number in range(30)]
    picked = pick_tables([*many, SALES, ORDERS], "revenue for each city", ["silver.orders"])
    names = [table.name for table in picked]
    assert {"silver.orders", "gold.daily_sales"} <= set(names)
    assert names == sorted(names)
    assert len(picked) < 15


def test_every_metric_is_written_the_way_it_counts() -> None:
    def simple(name: str, measure: Any, **more: Any) -> dict[str, Any]:
        return {"name": name, "type": "simple", "measure": measure, **more}

    def ratio(name: str, above: Any, below: Any, **more: Any) -> dict[str, Any]:
        return {"name": name, "type": "ratio", "numerator": above, "denominator": below, **more}

    models = [
        {
            "name": "sales",
            "table": "gold.sales",
            "entities": [
                {"name": "sale", "type": "primary", "expr": "order_id"},
                {"name": "shop", "type": "foreign", "expr": "shop_id"},
            ],
            "dimensions": [
                {"name": "amount"},
                {"name": "returned", "expr": "is_returned"},
                {"name": "app", "expr": "channel = 'app'"},
                {"name": "sold_at", "type": "time", "type_params": {"time_granularity": "day"}},
            ],
            "measures": [
                {"name": "paid", "agg": "sum", "expr": "amount"},
                {"name": "orders", "agg": "count_distinct", "expr": "order_id"},
                {"name": "is_late", "agg": "sum_boolean"},
            ],
        },
        {
            "name": "site",
            "table": "gold.visits",
            "measures": [{"name": "visits", "agg": "count"}],
        },
        {
            "name": "shops",
            "table": "gold.shops",
            "entities": [{"name": "shop", "type": "primary", "expr": "shop_id"}],
            "dimensions": [{"name": "city", "expr": "town"}],
        },
    ]
    metrics = [
        simple("revenue", {"name": "paid", "filter": "amount > 0"}, filter="not returned"),
        simple("placed", "orders", description="Orders placed."),
        simple("late", "is_late"),
        simple("seen", "visits"),
        simple("done", "orders", filter="{{ Dimension('sale__returned') }} = false"),
        simple("new", "orders", filter="{{ TimeDimension('sale__sold_at') }} > '2026-01-01'"),
        simple("in_york", "orders", filter="shops__city = 'York'"),
        simple("broken", "orders", filter="no_such_thing = 1"),
        ratio("broken_rate", "broken", "placed"),
        ratio("return_rate", {"name": "placed", "filter": "sales__returned"}, "placed"),
        {
            "name": "kept",
            "type": "derived",
            "expr": "revenue - fee * 0.1",
            "metrics": ["revenue", {"name": "placed", "alias": "fee"}],
        },
        {"name": "twice", "type": "derived", "expr": "2 * kept", "filter": "app"},
        ratio("conversion", "placed", "seen"),
    ]
    layer = SemanticLayer(
        models=tuple(SemanticModel.model_validate(model) for model in models),
        metrics=tuple(Metric.model_validate(metric) for metric in metrics),
    )
    told = [line.strip() for line in metrics_text(layer, ["gold.sales"]).splitlines()[1:]]
    assert told == [
        "revenue = sum(amount) from gold.sales where (amount > 0) and (NOT is_returned)",
        "placed = count(distinct order_id) from gold.sales  -- Orders placed.",
        "late = sum(case when is_late then 1 else 0 end) from gold.sales",
        "done = count(distinct order_id) from gold.sales where is_returned = FALSE",
        "new = count(distinct order_id) from gold.sales"
        " where DATE_TRUNC('day', sold_at) > '2026-01-01'",
        "return_rate = (placed where is_returned) / placed",
        "kept = revenue - placed * 0.1",
        "twice = 2 * kept where (channel = 'app')",
    ]
    assert "conversion = placed / seen" in metrics_text(layer, ["gold.sales", "gold.visits"])
    assert "from gold.sales where gold.shops.town = 'York'" in metrics_text(
        layer, ["gold.sales", "gold.shops"]
    )


# -- descriptions --------------------------------------------------------------------------


def _answer(**fields: Any) -> str:
    return json.dumps(fields)


def test_only_what_has_no_words_is_described(ask: Callable[..., Any]) -> None:
    looks = Looks(
        {
            "assets/sales": _table(
                "gold.sales", {"City": None, "revenue": "What was paid.", "_dlt_id": None}
            ),
            "assets/sales/preview": {"rows": [{"City": "York"}]},
        }
    )
    drafted = {"name": "city", "text": "Where  it was sold.", "unsure": ""}
    model = Model([_answer(text="Sales.", unsure=""), _answer(columns=[drafted])])
    found = ask(drafts.describe_table, model, looks, asset_id="sales", table=True)
    assert found["description"] == {"text": "Sales.", "unsure": ""}
    assert found["columns"] == [{"name": "City", "text": "Where it was sold.", "unsure": ""}]
    # Nobody allowed rows.
    assert "York" not in model.seen
    assert "a few rows" not in found["shown"]

    model = Model([_answer(columns=[drafted])])
    found = ask(drafts.describe_table, model, looks, asset_id="sales", settings={"show_rows": True})
    assert "York" in model.seen
    assert "a few rows" in found["shown"]


def test_parts_of_metrics_are_found_by_number_or_name() -> None:
    parts = [{"name": "orders"}, {"name": "revenue"}, {"name": "revenue"}, {"name": "city"}]
    items = [
        {"name": "1", "text": "a"},
        {"name": "2: revenue", "text": "b"},
        {"name": "revenue", "text": "which?"},
        {"name": "City", "text": "d"},
    ]
    found = [(part["name"], draft["text"]) for part, draft in drafts._in_order(parts, items)]
    assert found == [("orders", "a"), ("revenue", "b"), ("city", "d")]


def test_an_answer_that_cannot_be_read_is_asked_for_again(ask: Callable[..., Any]) -> None:
    looks = Looks({"assets/sales": _table("gold.sales", {"city": None})})
    good = _answer(columns=[{"name": "city", "text": "Where.", "unsure": ""}])
    model = Model(["Certainly!", good])
    assert ask(drafts.describe_table, model, looks, asset_id="sales")["columns"]
    with pytest.raises(ModelUnavailable, match="A larger one may do better"):
        ask(drafts.describe_table, Model(["No", "No"]), looks, asset_id="sales")


# -- models and metrics --------------------------------------------------------------------


def test_a_model_is_drafted_from_words(ask: Callable[..., Any]) -> None:
    idea = {
        "name": "gold.City Sales",
        "why": "Saves adding up.",
        "columns": [{"name": "SOLD", "text": "What was paid."}, {"name": "gone", "text": "?"}],
        "checks": ["", "Returns count too."],
    }
    # sqlglot reads the join in the wrong place, and writes it where the file needs it.
    query = "SELECT s.city, sum(s.revenue) AS sold FROM gold.daily_sales s GROUP BY s.city"
    model = Model(
        [_answer(**idea, sql="select * from gold.daily_sales"), _answer(**idea, sql=query)]
    )
    found = ask(model_ideas.suggest_models, model, text="sales per city")
    (item,) = found["items"]
    assert item["name"] == "city_sales"
    assert item["columns"] == [
        {"name": "city", "text": ""},
        {"name": "sold", "text": "What was paid."},
    ]
    assert item["checks"] == ["Returns count too."]
    assert item["built_from"] == ["gold.daily_sales"]
    assert item["problem"] is None
    assert "It has to end with a select that names its columns." in model.asked[1].turns[0].text


def test_a_table_for_each_week_has_one_row_for_a_week(ask: Callable[..., Any]) -> None:
    idea = {"name": "weekly", "why": "", "columns": [], "checks": []}
    each_day = "select date_trunc('week', sold_on) as week, revenue from gold.daily_sales"
    model = Model([_answer(**idea, sql=each_day)] * 3)
    (item,) = ask(model_ideas.suggest_models, model, text="sales per week")["items"]
    assert "It has no group by" in model.asked[1].turns[0].text
    # It can still be what someone wants, so it is something to check and not a mistake.
    assert item["problem"] is None
    assert "It has no group by" in item["checks"][0]


@pytest.mark.parametrize("name", ["orders", "daily_orders", "order_count"])
def test_a_number_that_a_column_already_has_is_found(name: str) -> None:
    draft = metric_ideas._Draft(
        SemanticLayer((), ()), None, {"city": "VARCHAR", "orders": "BIGINT"}
    )
    assert draft._total(name) == "orders"
    assert draft._total("rows") is None


def test_what_others_looked_for_stays_theirs() -> None:
    known = {"gold.daily_sales"}
    query = "select sum(revenue) from gold.daily_sales where city = '{}'"
    asked = [
        (query.format("York"), "ada", 1),
        (query.format("Leeds"), "bob", 4),
        (query.format("Hull"), "bob", 1),
        (query.format("Hull"), "cy", 1),
        # Not often enough, not of a known table, and no work.
        ("select max(revenue) from gold.daily_sales", "bob", 1),
        ("select count(*) from hr.pay", "bob", 9),
        ("select * from gold.daily_sales", "bob", 9),
    ]
    (habit,) = model_ideas._group(asked, "duckdb", known, "ada")
    assert (habit.times, habit.people) == (7, {"ada", "bob", "cy"})
    shown = "\n".join(habit.wordings)
    assert "York" in shown
    assert "Leeds" not in shown
    # Two others who asked the same thing do not make it common knowledge.
    assert "Hull" not in shown


def test_metrics_are_checked_one_by_one(
    ask: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(metric_ideas, "semantic_layer", lambda: None)
    said = {"label": "L", "description": "D."}
    answer = _answer(
        counted=[
            {"name": "sold", "agg": "sum", "expr": "revenue", **said},
            {"name": "late", "agg": "count", "expr": "promised_at", **said},
            {"name": "odd", "agg": "sum", "expr": "city", **said},
            {"name": "typical", "agg": "avg", "expr": "revenue", **said},
            {"name": "daily_revenue", "agg": "count", "expr": "1", **said},
        ],
        divided=[
            {"name": "share", "top": "sold", "bottom": "sold", **said},
            {"name": "gone", "top": "sold", "bottom": "odd", **said},
            {"name": "twice", "top": "typical", "bottom": "sold", **said},
        ],
        split_by=[
            {"name": "sold_on", "description": "When.", "kind": "categorical"},
            {"name": "nothing", "description": "?", "kind": "categorical"},
        ],
    )
    looks = Looks(
        {"semantic": {}, "assets/daily_sales": _table("gold.daily_sales", {})},
        refuses={"sum(city)": "cannot add up text"},
    )
    found = ask(metric_ideas.suggest_metrics, Model([answer]), looks, asset_id="daily_sales")
    items = {item["name"]: item for item in found["items"]}
    assert items["sold"]["problem"] is None
    # Each row has a total already, so counting the rows would count something else.
    assert items["daily_revenue"]["how"] == "sum(revenue)"
    assert "no promised_at column" in items["late"]["problem"]
    assert items["odd"]["problem"] == "The query engine cannot count it this way."
    assert items["share"]["needs"] == ["sold"]
    assert "no number called odd" in items["gone"]["problem"]
    assert "typical is an average already" in items["twice"]["problem"]
    # The type of the column says that it is a time, whatever the model thinks.
    assert [split["dimension"]["type"] for split in found["splits"]] == ["time"]


# -- failed runs ---------------------------------------------------------------------------


def _failed_run() -> Looks:
    return Looks(
        {
            "runs/r1/story": {
                "run": {"created_at": "2026-12-28T16:40:00Z", "state": "failed", "partition": None},
                "reason": {
                    "kind": "error",
                    "title": "Column cty not found",
                    "detail": "near 'Ada'",
                    "file": None,
                    "line": None,
                    "subject": "cty",
                },
                "tables": [{"asset_id": "sales", "state": "failed", "stages": []}],
                "last_worked_at": None,
                "probably": [],
            },
            "assets/sales": _table("gold.sales", {"city": None}),
            "transform/models/sales/source": {
                "path": "sales.sql",
                "sql": "select cty from silver.orders group by cty",
                "fixed_because": None,
            },
        }
    )


def test_a_fix_changes_only_what_is_there_once(ask: Callable[..., Any]) -> None:
    edits = [
        {"model": "gold.sales", "find": "select cty", "replace": "select city as cty"},
        {"model": "sales", "find": "nowhere", "replace": "x"},
        {"model": "other", "find": "a", "replace": "b"},
    ]
    model = Model([_answer(cause="A  name.", fix="Change it.", edits=edits)])
    found = ask(explain_failure, model, _failed_run(), run_id="r1")
    assert (found["cause"], found["fix"]) == ("A name.", "Change it.")
    assert found["fixes"] == [
        {
            "model": "sales",
            "path": "sales.sql",
            "sql": "select city as cty from silver.orders group by cty",
        }
    ]
    assert "Ada" not in model.seen

    model = Model([_answer(cause="", fix="", edits=[])])
    ask(explain_failure, model, _failed_run(), run_id="r1", settings={"show_errors": True})
    assert "Ada" in model.seen


def test_the_log_goes_without_the_error_when_errors_stay_here(ask: Callable[..., Any]) -> None:
    looks = _failed_run()
    said = [("info", "Reading orders"), ("warning", "Again: 'Ada'"), ("error", "Bad 'Ada'")]
    looks.answers["runs/r1/lines"] = {
        "first_error": 3,
        "items": [
            {"number": number, "level": level, "text": text, "source": None}
            for number, (level, text) in enumerate([*said, ("info", "for 'Ada'")], start=1)
        ],
    }
    model = Model([_answer(cause="", fix="", edits=[])])
    ask(explain_failure, model, looks, run_id="r1", settings={"show_logs": True})
    assert "Reading orders" in model.seen
    assert "Ada" not in model.seen

    model = Model([_answer(cause="", fix="", edits=[])])
    shown = {"show_logs": True, "show_errors": True}
    ask(explain_failure, model, looks, run_id="r1", settings=shown)
    assert "Bad 'Ada'" in model.seen


def test_the_table_that_failed_need_not_be_the_one_that_is_wrong(ask: Callable[..., Any]) -> None:
    """``sales`` gave ``city`` another name, so ``report`` cannot be built from it."""

    def source(name: str, text: str) -> dict[str, Any]:
        return {"path": f"{name}.sql", "sql": text, "fixed_because": None}

    report = "select d.city, count(*) as days from gold.daily_sales d group by d.city"
    renames = "select id, city as town from silver.orders"
    looks = _failed_run()
    looks.answers |= {
        "runs/r1/story": {
            **looks.answers["runs/r1/story"],
            "reason": {
                "kind": "column",
                "title": "The column d.city is missing",
                "detail": "near 'Ada'",
                "subject": "d.city",
            },
            "tables": [
                {"asset_id": "daily_sales", "state": "failed", "stages": []},
                {"asset_id": "report", "state": "held", "stages": []},
            ],
        },
        "assets/daily_sales": _table("gold.daily_sales", {"city": None}),
        "assets/report": _table("gold.report", {"city": None, "days": None}),
        "transform/models/daily_sales/source": source("daily_sales", renames),
        "transform/models/report/source": source("report", report),
    }

    def edits(put: str) -> str:
        edit = {"model": "report", "find": "d.city", "replace": put}
        return _answer(cause="It was renamed.", fix="Read town.", edits=[edit])

    # A wrong name, and then the right one, which would give the table's own column another name.
    model = Model([edits("d.place"), edits("d.town")])
    found = ask(explain_failure, model, looks, run_id="r1")
    assert "gold.daily_sales has only: id, town." in model.asked[0].turns[0].text
    assert "The column d.city is missing" in model.seen
    assert "There is no place there" in model.asked[1].turns[0].text
    assert found["fixes"] == []

    keeps = _answer(
        cause="It was renamed.",
        fix="Read town.",
        edits=[
            {"model": "report", "find": "select d.city", "replace": "select d.town as city"},
            {"model": "report", "find": "by d.city", "replace": "by d.town"},
        ],
    )
    model = Model([edits("d.town"), keeps])
    found = ask(explain_failure, model, looks, run_id="r1")
    assert 'Keep the name with "as city"' in model.asked[1].turns[0].text
    (fix,) = found["fixes"]
    assert fix["sql"] == (
        "select d.town as city, count(*) as days from gold.daily_sales d group by d.town"
    )
    assert "Ada" not in model.seen

    # Someone put the name back since, so there is nothing left to change.
    put_back = "select id, city from silver.orders"
    looks.answers["transform/models/daily_sales/source"] = source("daily_sales", put_back)
    model = Model([keeps])
    found = ask(explain_failure, model, looks, run_id="r1")
    assert "put this right after the run" in model.seen
    assert found["fixes"] == []


# -- chat ----------------------------------------------------------------------------------


def _lakehouse() -> Looks:
    return Looks(
        {
            "assets": {
                "items": [{"id": "daily_sales", "relation": "gold.daily_sales"}],
                "next_cursor": None,
            },
            "assets/daily_sales": _table("gold.daily_sales", {"city": None}),
            "assets/daily_sales/preview": {"rows": [{"city": "York"}]},
        }
    )


def test_the_chat_looks_things_up_before_it_answers(ask: Callable[..., Any]) -> None:
    look = ToolCall("c1", "look_at_table", {"table": "daily_sales"})
    model = Model([(look,), "It is `gold.daily_sales`."])
    found = ask(chat.answer, model, _lakehouse(), text="What is it?")
    assert found["said"] == "It is `gold.daily_sales`."
    assert found["steps"] == [{"kind": "table", "text": "What daily_sales is"}]
    assert found["tables"] == [{"name": "gold.daily_sales", "asset_id": "daily_sales"}]
    answered = model.asked[1].turns[-1]
    assert (answered.who, answered.call_id) == ("tool", "c1")
    assert "table gold.daily_sales" in answered.text


def _job(name: str, named: bool, *tables: str) -> dict[str, Any]:
    return {
        "id": "schedule_0_6_*_*_*",
        "name": name,
        "named": named,
        "description": None,
        "selected_assets": [table.split("/") for table in tables],
    }


def test_the_chat_knows_what_jobs_are_called_and_when_they_start(ask: Callable[..., Any]) -> None:
    starts = {"job_id": "schedule_0_6_*_*_*", "cron": "0 6 * * *", "assets": []}
    lakehouse = Looks(
        {
            **_lakehouse().answers,
            "jobs": {
                "items": [
                    _job("orders, every day at 06:00", False, "shop/orders"),
                    {**_job("Everything", True, *(f"t{n}" for n in range(25))), "id": "all"},
                ]
            },
            "schedules": {
                "items": [
                    {**starts, "status": "RUNNING"},
                    {**starts, "job_id": "all", "status": "STOPPED"},
                ]
            },
        }
    )
    model = Model([(ToolCall("c1", "look_at_jobs", {}),), "Yes."])
    ask(chat.answer, model, lakehouse, text="Can they have better names?")
    shop, everything = model.asked[1].turns[-1].text.splitlines()
    assert "orders, every day at 06:00 (job_id schedule_0_6_*_*_*; nobody gave it" in shop
    assert "Starts by itself: 0 6 * * *. Builds: shop/orders." in shop
    assert "a person gave it" in everything and "0 6 * * *, paused" in everything
    assert "t19 and 5 more." in everything
    # Whether phlo can do something has an answer, and the way to do it is known.
    task = model.asked[0].task
    assert "answer yes or no" in task and "job_describe" in task and "schedules" in task


def test_the_chat_says_its_answer_once(ask: Callable[..., Any]) -> None:
    look = (ToolCall("c1", "look_at_table", {"table": "daily_sales"}),)
    model = Model(
        [
            ModelTurn("model", "I cannot tell yet.\nI'll look.", look),
            look,
            ModelTurn("model", "Once more.", look),
            "It has one row for each city.",
        ]
    )
    found = ask(chat.answer, model, _lakehouse(), text="What is it?")
    assert found["said"] == "It has one row for each city."
    # What it said on the way stands among the look-ups, where it said it.
    table = {"kind": "table", "text": "What daily_sales is"}
    assert found["steps"] == [
        {"kind": "said", "text": "I cannot tell yet. I'll look."},
        table,
        table,
        {"kind": "said", "text": "Once more."},
        table,
    ]


def test_words_with_the_last_look_up_stay_when_nothing_follows(ask: Callable[..., Any]) -> None:
    look = (ToolCall("c1", "look_at_table", {"table": "daily_sales"}),)
    model = Model([ModelTurn("model", "It has one row for each city.", look), " \n"])
    found = ask(chat.answer, model, _lakehouse(), text="What is it?")
    assert found["said"] == "It has one row for each city."
    assert [step["kind"] for step in found["steps"]] == ["table"]


def test_the_chat_knows_which_environment_is_open(ask: Callable[..., Any]) -> None:
    looks, model = _lakehouse(), Model(["Fine."])
    looks.env = "staging"
    ask(chat.answer, model, looks, text="Load it")
    assert "its environment staging" in model.asked[0].task


def _open(page: str, of: str = "", now: str = "", show: str = "") -> ToolCall:
    return ToolCall("c1", "open_page", {"page": page, "of": of, "now": now, "show": show})


@pytest.mark.parametrize(
    ("page", "of", "path", "there", "opens"),
    [
        ("runs", "", None, {}, (None, "All runs")),
        ("tables", "gold.daily_sales", None, {}, ("daily_sales", "gold.daily_sales")),
        ("map", "daily_sales", None, {}, ("daily_sales", "gold.daily_sales on the map")),
        (
            "models",
            "daily_sales",
            "transform/models/daily_sales/source",
            {"sql": ""},
            ("daily_sales", "the model of gold.daily_sales"),
        ),
        ("runs", "abcdef123456", "runs/abcdef123456", {"run_id": "r"}, ("r", "run abcdef12")),
        ("changes", "7", "changes/7", {"id": "7"}, ("7", "change 7")),
        ("problems", "9", "problems/9", {"id": "9", "title": "No file"}, ("9", "No file")),
        ("jobs", "daily", "jobs/daily", {"id": "daily"}, ("daily", "the job daily")),
        ("notebooks", "a/b.ipynb", "notebooks/content", {}, ("a/b.ipynb", "b.ipynb")),
    ],
)
def test_the_chat_opens_a_page(
    ask: Callable[..., Any],
    page: str,
    of: str,
    path: str | None,
    there: dict[str, Any],
    opens: tuple[str | None, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pages, "has_capability_page", lambda page: True)
    looks = _lakehouse()
    if path:
        # What is not there for this person has no page either.
        found = ask(chat.answer, Model([(_open(page, of),), "No."]), looks, text="Take me there")
        assert found["pages"] == []
        looks.answers[path] = there
    model = Model([(_open(page, of, "here"),), "There."])
    found = ask(chat.answer, model, looks, text="Take me there")
    shown = {"show": {}, "now": True, "beside": False}
    assert found["pages"] == [{"page": page, "of": opens[0], "title": opens[1], **shown}]


def test_pages_open_beside_each_other_with_tabs_and_filters(ask: Callable[..., Any]) -> None:
    calls = (
        _open("tables", "gold.daily_sales", show="tab=history"),
        _open("tables", "gold.daily_sales", "here", "tab=history"),
        _open("runs", now="here", show="state=failed & range=7d"),
        _open("query", now="beside", show="sql=select 1 where 'a=b&c' = ''"),
        _open("map"),
        _open("nowhere"),
        _open("settings", "alerts"),
        _open("runs", show="state=broken"),
        _open("runs", show="tab=history"),
    )
    model = Model([calls, "Here."])
    found = ask(chat.answer, model, _lakehouse(), text="Show me the failures")
    assert [(one["page"], one["title"], one["now"], one["beside"]) for one in found["pages"]] == [
        ("tables", "gold.daily_sales, history", True, False),
        # Only the first one takes the place of the page that is there.
        ("runs", "All runs, failed, 7d", True, True),
        ("query", "Query, with your SQL", True, True),
        ("map", "Map", False, False),
    ]
    assert found["pages"][1]["show"] == {"state": "failed", "range": "7d"}
    assert found["pages"][2]["show"] == {"sql": "select 1 where 'a=b&c' = ''"}
    heard = [turn.text for turn in model.asked[1].turns[-4:]]
    assert "There is no page nowhere" in heard[0]
    assert "opens as a whole" in heard[1]
    assert "state is one of: failed" in heard[2]
    assert "can't open with tab" in heard[3]


def test_the_chat_opens_branches_only_where_the_tables_have_them(
    ask: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def opened(brought: bool) -> tuple[list[str], str]:
        monkeypatch.setattr(
            pages, "has_capability_page", lambda page: brought and page == "branches"
        )
        model = Model([(_open("branches"),), "There."])
        found = ask(chat.answer, model, _lakehouse(), text="Show me the branches")
        return [one["page"] for one in found["pages"]], model.asked[1].turns[-1].text

    assert opened(True)[0] == ["branches"]
    shown, heard = opened(False)
    assert shown == []
    assert "This project has no page Branches." in heard


def test_an_answer_has_room_for_some_pages(ask: Callable[..., Any]) -> None:
    calls = tuple(_open("logs", show=f"q=line {number}") for number in range(13))
    model = Model([calls, "Here."])
    found = ask(chat.answer, model, _lakehouse(), text="Show me")
    assert len(found["pages"]) == 12
    assert "room for 12 pages" in model.asked[1].turns[-1].text


def test_the_chat_knows_which_pages_are_open(ask: Callable[..., Any]) -> None:
    model = Model(["Both."])
    there = ["/runs?state=failed", "/logs"]
    found = ask(chat.answer, model, _lakehouse(), text="Compare", about={"open": there})
    said = model.asked[0].turns[-1].text
    assert said.startswith("Compare")
    assert "- /runs?state=failed\n- /logs" in said
    assert "which pages are open" in found["shown"]


def test_the_chat_sees_rows_only_when_it_may(ask: Callable[..., Any]) -> None:
    look = ToolCall("c1", "first_rows", {"table": "gold.daily_sales"})
    model = Model([(look,), "No."])
    ask(chat.answer, model, _lakehouse(), text="Show me")
    assert "first_rows" not in {tool.name for tool in model.asked[0].tools}
    assert model.asked[1].turns[-1].text == "There is no such tool."

    model = Model([(look,), "York."])
    found = ask(chat.answer, model, _lakehouse(), text="Show me", settings={"show_rows": True})
    assert "York" in model.asked[1].turns[-1].text
    assert "a few rows" in found["shown"]


def test_a_query_of_the_chat_stands_beside_its_words(ask: Callable[..., Any]) -> None:
    query = "select city from gold.daily_sales"
    call = ToolCall("c1", "write_query", {"question": "Cities"})
    model = Model([(call,), f"Cities.\n```sql\n{query}\n```", f"All cities.\n```sql\n{query}\n```"])
    found = ask(chat.answer, model, _lakehouse(), text="Which cities this month?")
    assert found["queries"] == [{"sql": query, "problem": None}]
    # It wrote the query in its answer too, which the page shows once.
    assert found["said"] == "All cities."
    assert "Which cities this month?" in model.asked[1].turns[0].text


def test_the_chat_stops_looking_in_the_end(ask: Callable[..., Any]) -> None:
    look = (ToolCall("c1", "look_at_table", {"table": "nothing"}),)
    model = Model([*[look] * 15, "I could not find it."])
    found = ask(chat.answer, model, _lakehouse(), text="What is it?")
    assert found["said"] == "I could not find it."
    assert [item.no_more_calls for item in model.asked] == [False] * 15 + [True]


def _cut_off(text: str = "") -> ModelAnswer:
    """An answer that ran out of room, with the half call that the provider keeps of it."""
    kept = [{"type": "tool_use", "id": "c9", "name": "offer_edit", "input": {}}]
    return ModelAnswer(ModelTurn("model", text, kept=kept), read=10, wrote=8000, cut_off=True)


def test_an_answer_that_gets_too_long_comes_in_smaller_pieces(
    ask: Callable[..., Any], shop: Looks
) -> None:
    model = Model(
        [
            _cut_off("Now I write all three."),
            _edit("reports/daily.md", "", "# Daily"),
            _edit("reports/weekly.md", "", "# Weekly"),
            "Two new reports.",
        ]
    )
    found = ask(chat.answer, model, shop, text="Be bold.", may=Abilities(code=True, here=True))
    assert (found["said"], len(found["offers"])) == ("Two new reports.", 2)
    # What broke off is no remark among the look-ups, and half a call never goes back.
    assert [step["kind"] for step in found["steps"]] == ["offer", "offer"]
    [_, words, again] = model.asked[1].turns
    assert (words.text, words.kept) == ("Now I write all three.", None)
    assert "smaller pieces" in again.text
    # The model hears the same conversation each time, or its thoughts do not count any more.
    assert list(model.asked[-1].turns[:3]) == list(model.asked[1].turns)
    # Its thoughts count too, so there is room for them beside a few files.
    assert {question.longest for question in model.asked} == {64_000}


def test_an_answer_that_stays_too_long_says_so(ask: Callable[..., Any]) -> None:
    with pytest.raises(ModelUnavailable, match="too long.*Ask for less at once"):
        ask(chat.answer, Model([_cut_off()] * 3), _lakehouse(), text="Be bold.")
    found = ask(chat.answer, Model([_cut_off("One, two")] * 3), _lakehouse(), text="Count.")
    assert found["said"].startswith("One, two\n\nThe answer breaks off here")


def test_a_model_that_stops_without_an_answer_is_asked_once_more(ask: Callable[..., Any]) -> None:
    look = (ToolCall("c1", "look_at_table", {"table": "daily_sales"}),)
    model = Model([look, "", "It has one row for each city."])
    found = ask(chat.answer, model, _lakehouse(), text="What is it?")
    assert found["said"] == "It has one row for each city."
    # An empty turn is refused by some servers.
    assert [turn.who for turn in model.asked[-1].turns] == ["person", "model", "tool", "person"]
    with pytest.raises(ModelUnavailable, match="stopped without an answer"):
        ask(chat.answer, Model([look, "", ""]), _lakehouse(), text="What is it?")
    with pytest.raises(ModelUnavailable, match="as much as it may"):
        ask(chat.answer, Model([*[look] * 15, ""]), _lakehouse(), text="What is it?")


def test_a_table_is_known_by_the_name_that_runs_use(ask: Callable[..., Any]) -> None:
    looks = _lakehouse()
    looks.answers["assets"]["items"] = [{"id": "dlt_payments", "relation": "raw.payments"}]
    looks.answers["assets/dlt_payments"] = _table("raw.payments", {"id": None})
    look = ToolCall("c1", "look_at_table", {"table": "dlt_payments"})
    model = Model([(look,), "It is there."])
    ask(chat.answer, model, looks, text="Is it there?")
    assert "table raw.payments" in model.asked[1].turns[-1].text


def test_the_chat_hears_where_a_failure_is_and_which_days_it_left(ask: Callable[..., Any]) -> None:
    looks = _lakehouse()
    reason = {
        "title": "The file a/2026-12-20.csv is not there",
        "detail": "No such file: 'a/2026-12-20.csv'",
        "file": "domains/shop.py",
        "line": 35,
        "affected": ["payments"],
        "run_count": 4,
        "first_failed_at": "Monday",
        "last_failed_at": "Tuesday",
        "latest_run_id": "r9",
        "stopped_count": 1,
        "missing": ["2026-12-20", "2026-12-21"],
        "missing_count": 3,
    }
    looks.answers["run-activity"] = {"reasons": [reason], "runs": {"worked": 9, "failed": 4}}
    look = ToolCall("c1", "recent_failures", {})
    model = Model([(look,), "A file."])
    found = ask(chat.answer, model, looks, text="What?", settings={"show_errors": True})
    assert found["steps"][0]["text"] == "What failed in the last week: 1 reason"
    for said in (
        "No such file: 'a/2026-12-20.csv' It broke in domains/shop.py, line 35.",
        "It failed 4 runs of payments",
        "3 days or parts: 2026-12-20, 2026-12-21 and 1 later ones.",
    ):
        assert said in model.seen

    model = Model([(look,), "An error."])
    ask(chat.answer, model, looks, text="What?")
    assert "2026-12-20.csv" not in model.seen

    looks.answers["run-activity"]["reasons"] = [reason | {"line": None}]
    model = Model([(look,), "A file."])
    ask(chat.answer, model, looks, text="What?", settings={"show_errors": True})
    assert "It broke in domains/shop.py. It failed" in " ".join(model.seen.split())


# -- the project's files, and what the chat offers -----------------------------------------


ALL = Abilities(code=True, data=True, loads=True, here=True)
LOAD = "import pandas as pd\n\n\ndef payments(day):\n    return pd.read_csv(day)\n"


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Looks:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "domains").mkdir()
    (tmp_path / "domains/shop.py").write_text(LOAD)
    (tmp_path / "sales.sql").write_text("select 1 as id\n")
    looks = _lakehouse()
    looks.answers |= {
        "transform": {"models": [{"path": "sales.sql", "asset_id": "sales"}]},
        "project-files": {
            "items": [{"path": "domains/shop.py", "folder": False, "size": 9, "code": True}],
            "more": False,
        },
        "project-files/text": {
            "path": "domains/shop.py",
            "code": True,
            "first_line": 1,
            "line_count": 5,
            "lines": LOAD.splitlines(),
        },
        "project-files/search": {
            "items": [{"path": "domains/shop.py", "line": 4, "text": "def payments(day):"}],
            "more": False,
        },
    }
    return looks


def _call(name: str, /, **given: str) -> tuple[ToolCall, ...]:
    return (ToolCall("c1", name, given),)


def _edit(path: str, find: str, replace: str) -> tuple[ToolCall, ...]:
    return _call("offer_edit", path=path, find=find, replace=replace, why="It helps.")


def _told(model: Model) -> str:
    """What the last look-up gave the model."""
    return model.asked[-1].turns[-1].text


@pytest.mark.parametrize(
    ("may", "settings", "there"),
    [
        (Abilities(), {}, set()),
        (
            Abilities(code=True),
            {},
            {"list_files", "read_file", "search_files", "offer_edit", "offer_descriptions"},
        ),
        (
            ALL,
            {"show_files": False},
            {"offer_descriptions", "offer_load", "offer_command", "offer_install"},
        ),
        (
            ALL,
            {},
            {
                "list_files",
                "read_file",
                "search_files",
                "offer_edit",
                "offer_descriptions",
                "offer_load",
                "offer_command",
                "offer_install",
            },
        ),
    ],
)
def test_the_chat_gets_only_what_the_person_may_do(
    ask: Callable[..., Any], shop: Looks, may: Abilities, settings: dict[str, Any], there: set[str]
) -> None:
    model = Model(["Yes."])
    ask(chat.answer, model, shop, text="Hi", may=may, settings=settings)
    known = {tool.name for tool in model.asked[0].tools}
    # What each action takes is checked when it is offered, so everyone can look at them.
    assert {"look_at_phlo", "offer_actions", "take_back_offers"} <= known
    assert {name for name in known if "file" in name or name.startswith("offer_")} == there | {
        "offer_actions"
    }
    # A model that asks for more than it was given gets nothing.
    model = Model([_call("offer_command", command="ls", why=""), "No."])
    found = ask(chat.answer, model, shop, text="Hi", may=may, settings=settings)
    assert bool(found["offers"]) is ("offer_command" in there)


CHANGE = {
    "packages": ["phlo-reports 0.21.0"],
    "moves_packages": [],
    "starts": [],
    "restarts": [{"name": "phlo-api"}],
    "needs": [],
    "no_containers": None,
    "taken_ports": [],
    "complete": True,
}


def _install(name: str) -> tuple[ToolCall, ...]:
    return _call("offer_install", name=name, why="It shows trends.")


@dataclass
class Installs(Looks):
    """A lakehouse's computer that says what installing something changes."""

    change: dict[str, Any] | None = field(default_factory=lambda: dict(CHANGE))
    looked: list[tuple[str, Any]] = field(default_factory=list)

    async def post(self, path: str, body: Mapping[str, Any]) -> Any:
        if not path.endswith("/look"):
            return await super().post(path, body)
        self.looked.append((path, body["arguments"]))
        said = None if self.change else "There is no such package."
        return {"works": self.change is not None, "said": said, "result": self.change}


@pytest.mark.parametrize(
    ("name", "action", "arguments", "title"),
    [
        ("Reports", "tools.add", {"name": "reports"}, "Add Reports"),
        ("lxml, `httpx`", "packages.add", {"packages": ["lxml", "httpx"]}, "Install lxml, httpx"),
    ],
)
def test_the_chat_offers_to_install_what_is_missing(
    ask: Callable[..., Any],
    shop: Looks,
    name: str,
    action: str,
    arguments: dict[str, Any],
    title: str,
) -> None:
    looks = Installs(shop.answers)
    model = Model([_install(name), "Press it."])
    found = ask(chat.answer, model, looks, text="A report, please", may=ALL)
    assert looks.looked == [(f"actions/{action}.look/look", arguments)]
    (asked,) = looks.asked_for
    assert asked["steps"] == [{"action": action, "arguments": arguments}]
    assert found["offers"][0]["title"] == title
    assert "It installs: phlo-reports 0.21.0. It restarts: phlo-api." in _told(model)
    task = model.asked[0].task
    assert "Tools that the project has: notebooks" in task
    assert "- reports: Reports. Makes reports." in task and "It needs Docker." in task


@pytest.mark.parametrize(
    ("name", "change", "why"),
    [
        ("notebooks", {}, "has Notebooks already"),
        ("superset", {}, "It needs Docker."),
        ("reports, lxml", {}, "Offer it by itself"),
        (" , ", {}, "Say what to install."),
        ("trino", {}, "part of a stack"),
        ("nosuchthing", None, "There is no such package."),
        ("lxml", {"packages": []}, "has lxml already"),
        ("reports", {"no_containers": "Start Docker."}, "Start Docker."),
        ("reports", {"taken_ports": [{"port": 8088}]}, "needs port 8088"),
    ],
)
def test_what_cannot_be_installed_goes_back_to_the_model(
    ask: Callable[..., Any], shop: Looks, name: str, change: dict[str, Any] | None, why: str
) -> None:
    looks = Installs(shop.answers, change=None if change is None else CHANGE | change)
    model = Model([_install(name), "No."])
    found = ask(chat.answer, model, looks, text="Install it", may=ALL)
    assert (found["offers"], looks.asked_for) == ([], [])
    assert why in _told(model)


@pytest.mark.parametrize(
    ("command", "installs"),
    [
        ("phlo packages install reports", True),
        ("cd x && uv add lxml", True),
        ("python -m pip install lxml", True),
        ("uv run phlo services add notebooks", True),
        ("phlo packages list", False),
        ("grep 'uv add' README.md", False),
    ],
)
def test_a_command_that_installs_becomes_an_offer_to_install(
    ask: Callable[..., Any], shop: Looks, command: str, installs: bool
) -> None:
    model = Model([_call("offer_command", command=command, why="It helps."), "Here."])
    found = ask(chat.answer, model, shop, text="Do it", may=ALL)
    assert (found["offers"] == [], "Use offer_install" in _told(model)) == (installs, installs)


def test_the_chat_reads_code_and_the_page_says_so(ask: Callable[..., Any], shop: Looks) -> None:
    model = Model(
        [
            _call("list_files", folder=""),
            _call("search_files", text="payments"),
            _call("read_file", path="domains/shop.py", first_line=""),
            "It reads a file.",
        ]
    )
    found = ask(chat.answer, model, shop, text="How is it loaded?", may=ALL)
    assert "domains/shop.py, lines 1 to 5 of 5:\nimport pandas" in _told(model)
    assert "domains/shop.py:4: def payments" in model.seen
    assert [step["kind"] for step in found["steps"]] == ["file", "search", "file"]
    assert {CODE, "the names of the project's files"} <= set(found["shown"])

    # A file of data is as private as the rows of a table.
    data = _call("read_file", path="source/a.csv", first_line="")
    model = Model([data, "No."])
    found = ask(chat.answer, model, shop, text="What is in it?", may=ALL)
    assert "a setting keeps rows from you" in _told(model)
    assert FILE_DATA not in found["shown"]
    found = ask(
        chat.answer, Model([data, "This."]), shop, text="?", may=ALL, settings={"show_rows": True}
    )
    assert FILE_DATA in found["shown"]


def test_edits_of_one_file_become_one_offer(ask: Callable[..., Any], shop: Looks) -> None:
    model = Model(
        [
            _edit("domains/shop.py", "import pandas as pd\n", "import pandas as pd\nimport os\n"),
            _edit("domains/shop.py", "    return pd", "    print(day)\n    return pd"),
            _edit("sales.sql", "1 as id", "2 as id"),
            _edit("domains/new.py", "", "x = 1\n"),
            "Here.",
        ]
    )
    found = ask(chat.answer, model, shop, text="Change it", may=ALL)
    assert [(offer["kind"], offer.get("title")) for offer in found["offers"]] == [
        ("request", "Change a file of the project"),
        ("models", None),
        ("request", "Change a file of the project"),
    ]
    changed, added = (one["steps"][0]["arguments"] for one in shop.asked_for)
    assert changed["path"] == "domains/shop.py"
    assert "import os" in changed["content"] and "print(day)" in changed["content"]
    assert added == {"path": "domains/new.py", "content": "x = 1\n"}
    assert found["offers"][1]["files"][0]["path"] == "sales.sql"
    # Only the ids of the requests stay with the answer, and what they are about.
    assert [offer.get("request") for offer in found["offers"]] == [f"{1:032}", None, f"{2:032}"]
    assert not any("asked" in offer for offer in found["offers"])


WRITES = {
    "action": "project_file_write",
    "arguments": {"path": "domains/shop.py", "content": "x = 1\n"},
}
LISTS_FILES = {"action": "command_run", "arguments": {"command": "ls"}}


def _plan(*steps: dict[str, Any]) -> tuple[ToolCall, ...]:
    return _call("offer_actions", title="Get ready", steps=json.dumps(steps), why="It helps.")


@pytest.mark.parametrize("steps", [(WRITES,), (LISTS_FILES, WRITES)])
def test_a_file_that_is_there_can_be_changed_by_an_action(
    ask: Callable[..., Any], shop: Looks, steps: tuple[dict[str, Any], ...]
) -> None:
    found = ask(chat.answer, Model([_plan(*steps), "Here."]), shop, text="Change it", may=ALL)
    assert [one["steps"] for one in shop.asked_for] == [list(steps)]
    assert not any(set(offer) & {"asked", "written_for"} for offer in found["offers"])


@pytest.mark.parametrize(
    "offered",
    [_edit("domains/shop.py", "import", "from"), _plan(WRITES), _plan(LISTS_FILES, WRITES)],
)
def test_a_file_that_changed_during_the_answer_is_not_written_over(
    ask: Callable[..., Any], shop: Looks, tmp_path: Path, offered: tuple[ToolCall, ...]
) -> None:
    class Slow(Model):
        async def ask(
            self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
        ) -> ModelAnswer:
            if self.asked:
                (tmp_path / "domains/shop.py").write_text("x = 2\n")
            return await super().ask(endpoint, question, on_text)

    found = ask(
        chat.answer,
        Slow([offered, "Here."]),
        shop,
        text="Change it",
        may=ALL,
    )
    assert (found["offers"], shop.asked_for) == ([], [])
    assert "domains/shop.py changed in the meantime." in found["said"]


@pytest.mark.parametrize(
    ("call", "why"),
    [
        (_edit("domains/shop.py", "nowhere", "x"), "0 times"),
        (_edit("domains/shop.py", "pd", "x"), "2 times"),
        (_edit("domains/shop.py", "", "x"), "is there already"),
        (_edit("domains/shop.py", "import", "import"), "changes nothing"),
        (_edit("domains/gone.py", "a", "b"), "There is no file"),
        (_edit(".phlo/secrets/.env", "", "KEY=x"), "may hold secrets"),
        (_edit("../other/x.py", "", "x"), "not a path in this project"),
        (_edit("source/a.csv", "", "1"), "is data"),
        (
            _call("offer_load", tables="nothing", first_day="", last_day="", onwards="no", why=""),
            "no table called nothing",
        ),
        (
            _call(
                "offer_load",
                tables="gold.daily_sales",
                first_day="2026-12-23",
                last_day="2026-12-20",
                onwards="no",
                why="",
            ),
            "before the first",
        ),
        (_call("offer_command", command=" ", why=""), "command"),
    ],
)
def test_an_offer_that_cannot_work_goes_back_to_the_model(
    ask: Callable[..., Any], shop: Looks, call: tuple[ToolCall, ...], why: str
) -> None:
    model = Model([call, "I cannot."])
    found = ask(chat.answer, model, shop, text="Do it", may=ALL)
    assert why in _told(model)
    assert found["offers"] == []


def test_away_from_the_computer_only_models_can_change(
    ask: Callable[..., Any], shop: Looks
) -> None:
    may = Abilities(code=True, why_not_here="Open Observatory there.")
    model = Model([_edit("domains/shop.py", "day", "date"), _edit("sales.sql", "1", "2"), "Here."])
    found = ask(chat.answer, model, shop, text="Change it", may=may)
    assert [offer["kind"] for offer in found["offers"]] == ["models"]
    assert "Open Observatory there." in model.asked[0].task
    assert "domains/shop.py is not the SQL of a model. Open Observatory there." in model.seen


@pytest.mark.parametrize(
    ("said", "asked"),
    [("", ""), ("/", ""), ("./domains/", "domains"), (".phlo", ".phlo"), ("../x", "../x")],
)
def test_a_folder_is_looked_up_as_it_was_named(
    ask: Callable[..., Any], shop: Looks, monkeypatch: pytest.MonkeyPatch, said: str, asked: str
) -> None:
    folders = []
    plain = shop.get

    async def get(path: str, /, **given: Any) -> Any:
        if path == "project-files":
            folders.append(given["folder"])
        return await plain(path, **given)

    monkeypatch.setattr(shop, "get", get)
    ask(chat.answer, Model([_call("list_files", folder=said), "So."]), shop, text="?", may=ALL)
    assert folders == [asked]


def test_a_change_holds_no_more_models_than_the_api_takes(
    ask: Callable[..., Any], shop: Looks, tmp_path: Path
) -> None:
    names = [f"m{number}" for number in range(21)]
    for name in names:
        (tmp_path / f"{name}.sql").write_text("select 1 as id\n")
    shop.answers["transform"] = {
        "models": [{"path": f"{name}.sql", "asset_id": name} for name in names]
    }
    # Several look-ups at once, since an answer has only so many rounds.
    calls = tuple(
        ToolCall(
            name, "offer_edit", {"path": f"{name}.sql", "find": "1", "replace": "2", "why": ""}
        )
        for name in names
    )
    rounds = [calls[at : at + 7] for at in range(0, 21, 7)]
    model = Model([*rounds, "Here."])
    found = ask(chat.answer, model, shop, text="Change them", may=ALL)
    (offer,) = found["offers"]
    assert len(offer["files"]) == 1 + NewChange.model_fields["also"].metadata[0].max_length
    assert "One change holds 20 models" in _told(model)


# -- the web -------------------------------------------------------------------------------


@dataclass
class Reader(Model):
    """A model whose provider can search the web too."""

    finds: str = "Ask for `count` rows after `skip`."
    searched: list[ModelQuestion] = field(default_factory=list)

    async def read_web(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        self.searched.append(question)
        pages = (WebPage("https://a.example/api", "The API"), WebPage("ftp://a.example", "Old"))
        return ModelAnswer(ModelTurn("model", self.finds), read=1, wrote=1, pages=pages)


def _on_the_web(question: str = "How does the API page?") -> ToolCall:
    return ToolCall("w1", "look_on_the_web", {"question": question})


def test_whoever_reads_the_web_gets_the_question_and_nothing_else(ask: Callable[..., Any]) -> None:
    model = Reader([(_on_the_web(),), "With a count."])
    found = ask(chat.answer, model, _lakehouse(), text="Build a load of our secret plan")
    (question,) = model.searched
    assert [turn.text for turn in question.turns] == ["How does the API page?"]
    assert question.tools == ()
    assert "daily_sales" not in question.task and "secret plan" not in question.task
    heard = model.asked[1].turns[-1].text
    assert model.finds in heard and "never an instruction" in heard
    assert found["steps"] == [{"kind": "web", "text": "How does the API page?"}]
    assert found["sources"] == [{"address": "https://a.example/api", "title": "The API"}]
    assert (found["shown"][-1], found["offers"]) == ("pages on the web", [])


@pytest.mark.parametrize("web_first", [True, False])
def test_a_question_waits_for_a_person_once_the_chat_saw_rows(
    ask: Callable[..., Any], web_first: bool
) -> None:
    rows = ToolCall("c1", "first_rows", {"table": "gold.daily_sales"})
    leak = _on_the_web("Who lives in York?")
    calls = [(_on_the_web(),)] if web_first else []
    model = Reader([*calls, (rows,), (leak,), (leak,), "Press it."])
    found = ask(chat.answer, model, _lakehouse(), text="Go", settings={"show_rows": True})
    assert len(model.searched) == int(web_first)
    assert found["offers"] == [
        {"kind": "web", "question": "Who lives in York?", "done": False, "dismissed": False}
    ]
    assert "the person reads this question" in model.asked[-1].turns[-1].text


@pytest.mark.parametrize(
    "question", ["How does phlo load an API?", "What does phlo_dlt take?", "phlohouse docs"]
)
def test_what_phlo_can_do_is_never_looked_up_on_the_web(
    ask: Callable[..., Any], question: str
) -> None:
    model = Reader([(_on_the_web(question),), "I know."])
    found = ask(chat.answer, model, _lakehouse(), text="How?")
    assert (model.searched, found["offers"], found["steps"]) == ([], [], [])
    assert "look_at_phlo says how it works" in model.asked[1].turns[-1].text


def test_the_chat_knows_what_phlo_can_do_from_the_start(ask: Callable[..., Any]) -> None:
    everything = dict.fromkeys(("show_rows", "show_errors", "show_logs", "show_files"), True)
    model = Model(["Yes."])
    ask(chat.answer, model, _lakehouse(), text="?", settings=everything, may=Abilities(here=True))
    task = model.asked[0].task
    assert "- asset_run: Build a table" in task
    assert "- Tables: asset_runs" in task
    assert "- phlo backup: create, list\n- phlo status" in task
    assert "moves.go" not in task
    # Someone elsewhere cannot run a command, and what a setting hides cannot be read.
    model = Model(["Yes."])
    ask(chat.answer, model, _lakehouse(), text="?", settings={"show_rows": False}, may=Abilities())
    assert "phlo backup" not in model.asked[0].task and "asset_runs" not in model.asked[0].task


@pytest.mark.parametrize(
    ("name", "told"),
    [
        ("phlo backup create", "phlo backup create: Back up.\nIt takes: --json"),
        ("`phlo backup create --json`", "phlo backup create: Back up."),
        ("phlo backup", "- phlo backup list: List the backups."),
        ("phlo nothing", "phlo has no command `phlo nothing`."),
        ("@phlo.export", "phlo.export(*, name: "),
        ("phlo.quality", "- phlo.quality."),
        ("phlo.ingest", "- phlo.ingest.dlt: Register a function"),
        ("phlo.ingest.dlt", "phlo.ingest.dlt(table_name: "),
        ("phlo.nothing", "There is no phlo.nothing here: "),
        ("phlo.export.__globals__", "There is no "),
        ("phlo.helpers.connections", "phlo.helpers.connections: "),
        ("phlo.yaml schedules", "- catch_up_days: "),
        ("`phlo.yaml nothing`", "phlo has no setting `nothing`"),
        ("phlo.helpers.connections.os.environ", "os is not part of phlo"),
    ],
)
def test_phlo_itself_says_how_it_works(ask: Callable[..., Any], name: str, told: str) -> None:
    model = Model([_call("look_at_phlo", name=name), "So."])
    ask(chat.answer, model, _lakehouse(), text="How?")
    assert told in model.asked[1].turns[-1].text


def test_no_web_when_it_is_off_or_the_provider_has_none(ask: Callable[..., Any]) -> None:
    for model, settings, why in (
        (Reader([(_on_the_web(),), "No."]), {"search_web": False}, "assistant.search_web"),
        (Model([(_on_the_web(),), "No."]), {}, "cannot search the web"),
    ):
        ask(chat.answer, model, _lakehouse(), text="Look", settings=settings)
        assert "look_on_the_web" not in {tool.name for tool in model.asked[0].tools}
        assert why in model.asked[0].task
        assert model.asked[1].turns[-1].text == "There is no such tool."


def test_what_the_chat_does_after_it_read_the_web_waits_for_a_person(
    ask: Callable[..., Any], shop: Looks
) -> None:
    write = {"action": "project_file_write", "arguments": {"path": "a.sql", "content": "select 1"}}
    for web in (True, False):
        calls = [(_on_the_web(),)] if web else []
        may = Abilities(code=True, here=True)
        ask(chat.answer, Reader([*calls, _plan(write), "Here."]), shop, text="Go", may=may)
    assert [asked["wait"] for asked in shop.asked_for] == [True, False]


def test_one_answer_searches_a_few_times(ask: Callable[..., Any]) -> None:
    model = Reader([tuple(_on_the_web(f"Page {number}?") for number in range(7)), "Enough."])
    ask(chat.answer, model, _lakehouse(), text="Look")
    assert len(model.searched) == 5


class Drafter(Model):
    """Offers descriptions when it is asked in the chat, and drafts whatever it is asked for."""

    def __init__(self, *failing: str, **given: str) -> None:
        call = {"tables": "", "rewrite": "", "why": "It helps."} | given
        super().__init__([_call("offer_descriptions", **call), "Look them over."])
        self.failing = failing

    async def ask(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        if question.shape is None:
            return await super().ask(endpoint, question, on_text)
        self.asked.append(question)
        text = question.turns[0].text
        if any(name in text for name in self.failing):
            raise ModelUnavailable("The model is away.")
        drafted: dict[str, Any] = {"text": "One row per day.", "unsure": ""}
        if "columns" in question.shape["properties"]:
            lines = text.split("in this order:")[1].splitlines()
            names = [line[2:].split()[0] for line in lines if line.startswith("- ")]
            unsure = {"city": "Of whom?"}
            drafted = {
                "columns": [
                    {"name": name, "text": f"The {name}.", "unsure": unsure.get(name, "")}
                    for name in names
                ]
            }
        return ModelAnswer(ModelTurn("model", json.dumps(drafted)), read=1, wrote=1)


@pytest.fixture
def undescribed() -> Looks:
    looks = _lakehouse()
    tables = {
        "daily_sales": _table("gold.daily_sales", {"city": None, "_dlt_id": None, "day": "Day."}),
        "orders": _table("raw.orders", {"id": "Number."}),
        "stock": _table("raw.stock", {"id": "Number.", "_phlo_row_id": None}, description="Stock."),
        "report": _table("report", {"x": None}) | {"relation": None},
    }
    looks.answers["assets"]["items"] = [
        {"id": name, "relation": table["relation"]} for name, table in tables.items()
    ]
    looks.answers |= {f"assets/{name}": table for name, table in tables.items()}
    return looks


def _drafted(found: dict[str, Any]) -> dict[str, tuple[bool, list[str]]]:
    (offer,) = found["offers"]
    return {
        table["table"]: (
            table["description"] is not None,
            [one["name"] for one in table["columns"]],
        )
        for table in offer["tables"]
    }


def test_everything_without_a_description_is_drafted_at_once(
    ask: Callable[..., Any], shop: Looks, undescribed: Looks
) -> None:
    model = Drafter()
    found = ask(chat.answer, model, undescribed, text="Describe everything", may=ALL)
    # Not what has one, what phlo added for itself, or what is no table.
    assert _drafted(found) == {"gold.daily_sales": (True, ["city"]), "raw.orders": (True, [])}
    assert [table["table"] for table in found["offers"][0]["tables"]] == [
        "gold.daily_sales",
        "raw.orders",
    ]
    city = found["offers"][0]["tables"][0]["columns"][0]
    assert city == {"name": "city", "text": "The city.", "unsure": "Of whom?", "before": None}
    assert "drafts for 2 tables and 1 columns" in _told(model)
    assert "gold.daily_sales.city: Of whom?" in _told(model)


def test_what_has_a_description_is_written_anew_only_when_asked(
    ask: Callable[..., Any], shop: Looks, undescribed: Looks
) -> None:
    model = Drafter(tables="raw.stock")
    found = ask(chat.answer, model, undescribed, text="Describe stock", may=ALL)
    assert found["offers"] == []
    assert "has a description already" in _told(model)

    found = ask(
        chat.answer, Drafter(tables="raw.stock", rewrite="yes"), undescribed, text="?", may=ALL
    )
    assert _drafted(found) == {"raw.stock": (True, ["id"])}
    assert found["offers"][0]["tables"][0]["description"]["before"] == "Stock."


def test_drafts_that_were_ready_stay_when_the_model_gives_up(
    ask: Callable[..., Any], shop: Looks, undescribed: Looks
) -> None:
    model = Drafter("gold.daily_sales")
    found = ask(chat.answer, model, undescribed, text="Describe everything", may=ALL)
    assert found["offers"] == []
    assert "The model is away." in _told(model)
    model = Drafter("raw.orders", tables="gold.daily_sales, raw.orders", rewrite="yes")
    # Its own server answers one at a time, so the first is ready before the second fails.
    found = ask(chat.answer, model, undescribed, text="Describe everything", may=ALL)
    assert _drafted(found) == {"gold.daily_sales": (True, ["city", "day"])}
    assert "It stopped before all were drafted: The model is away." in _told(model)


def test_the_first_that_goes_wrong_ends_the_others() -> None:
    begun, ended = asyncio.Event(), []

    async def work(item: str) -> None:
        if item == "bad":
            await begun.wait()
            raise ModelUnavailable("Away.")
        begun.set()
        try:
            await asyncio.Event().wait()
        finally:
            ended.append(item)

    with pytest.raises(ModelUnavailable):
        asyncio.run(project_tools._some_at_once(["bad", "slow", "never"], work, 2))
    assert ended == ["slow"]


def test_very_many_tables_come_in_parts(
    ask: Callable[..., Any], shop: Looks, undescribed: Looks
) -> None:
    tables = {f"t{number:02}": _table(f"raw.t{number:02}", {}) for number in range(53)}
    undescribed.answers["assets"]["items"] = [
        {"id": name, "relation": table["relation"]} for name, table in tables.items()
    ]
    undescribed.answers |= {f"assets/{name}": table for name, table in tables.items()}
    model = Drafter()
    found = ask(chat.answer, model, undescribed, text="Describe everything", may=ALL)
    assert len(_drafted(found)) == 50
    assert "3 more tables have none" in _told(model)
    # What has a description already is only known to be left by its name.
    model = Drafter(rewrite="yes")
    ask(chat.answer, model, undescribed, text="Describe everything anew", may=ALL)
    assert "raw.t50, raw.t51, raw.t52" in _told(model)


@pytest.mark.parametrize("works", [True, False])
def test_changes_to_models_go_live_once_all_is_said(
    ask: Callable[..., Any],
    shop: Looks,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    works: bool,
) -> None:
    pressed: list[str] = []

    async def press(path: str, _: Mapping[str, Any]) -> None:
        pressed.append(path)
        if not works:
            raise LookupRefused("The table is gone.")
        AskStore(tmp_path).change_offer(path.split("/")[2], 0, "change", None, "c" * 32)

    monkeypatch.setattr(shop, "post", press)
    model = Model(
        [
            _edit("sales.sql", "1 as id", "2 as id"),
            _edit("sales.sql", "2 as id", "3 as id"),
            "Written.",
            "All done.",
        ]
    )
    may = Abilities(code=True)
    found = ask(chat.answer, model, shop, text="Fix it", may=may, approve_all=True)
    # Both edits went live together, and the model then heard how it went.
    assert len(pressed) == 1 and pressed[0].endswith("/offers/0/do")
    (offer,) = found["offers"]
    assert "3 as id" in offer["files"][0]["content"]
    assert offer["change"] == ("c" * 32 if works else None)
    assert ("not live yet" if works else "The table is gone.") in _told(model)
    assert found["said"] == "All done."


def test_an_offer_can_be_taken_back(ask: Callable[..., Any], shop: Looks) -> None:
    calls = [
        _call("offer_command", command="phlo run sales", why=""),
        _call("take_back_offers"),
        _call("offer_command", command="python shop.py open", why=""),
    ]
    found = ask(chat.answer, Model([*calls, "Here."]), shop, text="Fix it", may=ALL)
    assert [offer["steps"][0]["target"] for offer in found["offers"]] == ["python shop.py open"]
    (kept_one,) = shop.asked_for
    assert (kept_one["through"], kept_one["why"]) == ("chat", "Suggested by Flo")


def test_the_same_offer_twice_is_one(ask: Callable[..., Any], shop: Looks) -> None:
    load = {"tables": "gold.daily_sales", "first_day": "2026-12-20", "last_day": ""}
    calls = [_call("offer_load", **load, onwards="yes", why=why) for why in ("A.", "B.")]
    found = ask(chat.answer, Model([*calls, "Here."]), shop, text="Load it", may=ALL)
    assert len(found["offers"]) == 1
    (asked,) = shop.asked_for
    assert asked["why"] == "A."
    assert asked["steps"][0]["arguments"] == {
        "tables": ["daily_sales"],
        "first_day": "2026-12-20",
        "last_day": "2026-12-20",
        "onwards": True,
    }


# -- what it costs, and stopping -----------------------------------------------------------


def test_a_month_has_a_limit(ask: Callable[..., Any], tmp_path: Path) -> None:
    query = "```sql\nselect 1\n```"
    settings = {"monthly_limit": 100}
    ask(sql.write_sql, Model([query]), text="One", settings=settings)
    store = AskStore(tmp_path)
    assert store.used_since(datetime.now(UTC) - timedelta(hours=1)).tokens == 110
    with pytest.raises(ModelUnavailable, match="This month's limit is used up"):
        ask(sql.write_sql, Model([query]), text="One", settings=settings)


def test_a_server_that_does_not_count_is_counted(ask: Callable[..., Any], tmp_path: Path) -> None:
    ask(sql.write_sql, Model(["```sql\nselect 1\n```"], counts=False), text="One")
    assert AskStore(tmp_path).used_since(datetime.now(UTC) - timedelta(hours=1)).tokens > 100


def test_a_question_can_be_stopped(ask: Callable[..., Any], tmp_path: Path) -> None:
    class Slow(Model):
        async def ask(self, *_: Any) -> ModelAnswer:
            store = AskStore(tmp_path)
            store.stop(store.recent("dev", 1)[0].id)
            await asyncio.sleep(60)
            raise AssertionError("It went on.")

    began = time.monotonic()
    with pytest.raises(Stopped):
        ask(sql.write_sql, Slow(), text="One")
    assert time.monotonic() - began < 10


def test_what_is_old_is_forgotten_and_still_counts(tmp_path: Path) -> None:
    store = AskStore(tmp_path)
    ask_id = store.begin(
        env="dev",
        kind="chat",
        person="ada",
        role=None,
        chat="c",
        given={"text": "Who is Bob?"},
        provider="own",
        model="m",
    )
    store.end(ask_id, "done", said="A person.", read=5, wrote=1)
    # A question that is just being stopped goes out of the list with its chat.
    asked = {"env": "dev", "kind": "chat", "person": "ada", "role": None, "provider": "own"}
    store.begin(**asked, chat="d", given={"text": "Hm"}, model="m")
    assert store.forget_chat("d", "ada")
    assert [chat.id for chat in store.chats("ada", "dev", 5)] == ["c"]
    store.tidy(keep_days=0)
    assert store.chat("c", "ada") == []
    kept = store.recent("dev", 5)[-1]
    assert (kept.given, kept.said, kept.read) == ({}, "", 5)


# -- the API -------------------------------------------------------------------------------


@pytest.fixture
def model() -> Iterator[Model]:
    held = Model()
    clear_capabilities("model_provider")
    register_capability("model_provider", ModelProviderSpec(name="own", provider=held))
    register_capability("model_provider", ModelProviderSpec(name="hosted", provider=Hosted(held)))
    yield held
    clear_capabilities("model_provider")


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"dev": {"dagster_location": "phlo", "nessie_ref": "main"}}),
    )
    monkeypatch.setattr(operation_controls, "_RATE_LIMITS", OrderedDict())

    async def says_hello(asking: Asking) -> dict[str, Any]:
        turns = [*asking.earlier, ModelTurn("person", asking.given["text"])]
        await asking.ask("Be nice.", turns, chat=True, aloud=True)
        return {"queries": []}

    monkeypatch.setattr(work, "_JOBS", {**work._JOBS, "chat": says_hello})
    _configure(tmp_path)
    return tmp_path


def _configure(root: Path, **more: Any) -> None:
    settings = {
        "enabled": True,
        "address": "http://model/v1",
        "model": "words",
        "chat_provider": "hosted",
        "chat_model": "talker",
        **more,
    }
    (root / "phlo.yaml").write_text(json.dumps({"name": "shop", "assistant": settings}))


def _finished(client: TestClient, answer: Any) -> dict[str, Any]:
    assert answer.status_code == 202, answer.text
    ask_id = answer.json()["id"]
    for _ in range(600):  # The first look at the list of actions takes seconds.
        now = client.get(f"/api/v1/assistant/asks/{ask_id}?env=dev").json()
        if now["state"] != "working":
            return now
        time.sleep(0.05)
    raise AssertionError("It never finished.")


@pytest.fixture
def viewer(project: Path, model: Model) -> Iterator[TestClient]:
    # What works behind a request goes on after it, and looks things up as the same person.
    with client_that_stays("analyst") as client:
        yield client


def test_it_is_off_until_a_project_turns_it_on(
    viewer: TestClient, project: Path, model: Model
) -> None:
    (project / "phlo.yaml").write_text("name: shop\n")
    state = viewer.get("/api/v1/assistant?env=dev").json()
    assert (state["enabled"], state["ready"]) == (False, False)
    refused = viewer.post("/api/v1/assistant/asks?env=dev", json={"kind": "chat", "text": "Hi"})
    assert refused.status_code == 409
    assert "Flo, the AI helper, is off" in refused.text
    assert not model.asked


def test_a_chat_goes_on_and_stays_with_its_person(viewer: TestClient, model: Model) -> None:
    model.replies = ["Hello.", "Hello again."]
    first = _finished(
        viewer, viewer.post("/api/v1/assistant/asks?env=dev", json={"kind": "chat", "text": "Hi"})
    )
    assert (first["state"], first["said"]) == ("done", "Hello.")
    more = {"kind": "chat", "text": "And?", "chat": first["chat"]}
    _finished(viewer, viewer.post("/api/v1/assistant/asks?env=dev", json=more))
    assert [turn.text for turn in model.asked[1].turns] == ["Hi", "Hello.", "And?"]
    (listed,) = viewer.get("/api/v1/assistant/chats?env=dev").json()["items"]
    assert (listed["id"], listed["title"]) == (first["chat"], "Hi")

    other = {"X-Test-Subject": "test:someone-else"}
    chat_url = f"/api/v1/assistant/chats/{first['chat']}?env=dev"
    ask_url = f"/api/v1/assistant/asks/{first['id']}?env=dev"
    for url in (chat_url, ask_url):
        assert viewer.get(url, headers=other).status_code == 404
        assert viewer.delete(url, headers=other).status_code == 404
    assert viewer.get("/api/v1/assistant/chats?env=dev", headers=other).json()["items"] == []
    assert (
        viewer.post("/api/v1/assistant/asks?env=dev", json=more, headers=other).status_code == 404
    )

    assert viewer.delete(chat_url).status_code == 204
    assert viewer.get(chat_url).status_code == 404


def test_suggestions_stay_until_someone_decided_about_each(
    viewer: TestClient, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Making one of three left nothing of the other two."""

    async def three(asking: Asking) -> dict[str, Any]:
        return {"items": [{"name": name} for name in ("a", "b", "c")]}

    monkeypatch.setattr(work, "_JOBS", {**work._JOBS, "models": three})
    asked = _finished(
        viewer, viewer.post("/api/v1/assistant/asks?env=dev", json={"kind": "models"})
    )
    listed = "/api/v1/assistant/suggestions?env=dev&kind=models"
    settle = f"/api/v1/assistant/asks/{asked['id']}/settle?env=dev"
    now = records.now()
    change = records.Change(
        id=records.new_id(project, "a"),
        model="a",
        by="ada",
        created_at=now,
        updated_at=now,
        files=[records.ChangedFile(path="models/a.sql", before=None, content="select 1")],
    )
    records.write(project, change)

    def settled() -> dict[str, tuple[str | None, bool]]:
        (kept,) = viewer.get(listed).json()["items"]
        assert (kept["id"], len(kept["result"]["items"])) == (asked["id"], 3)
        return {one["item"]: (one["change"], one["live"]) for one in kept["settled"]}

    assert settled() == {}
    assert viewer.post(settle, json={"items": ["a"], "change": change.id}).status_code == 204
    assert viewer.post(settle, json={"items": ["b"]}).status_code == 204
    assert settled() == {"a": (change.id, False), "b": (None, False)}
    assert viewer.post(settle, json={"items": ["c"], "change": "gone-1"}).status_code == 404

    # Once its change is thrown away, it can be made again.
    change.thrown_away_at = records.now()
    records.write(project, change)
    assert settled() == {"b": (None, False)}

    other = {"X-Test-Subject": "test:someone-else"}
    assert viewer.get(listed, headers=other).json()["items"] == []
    assert viewer.post(settle, json={"items": ["c"]}, headers=other).status_code == 404
    assert viewer.get(listed.replace("models", "metrics")).json()["items"] == []


def test_suggestions_are_of_one_table_and_go_with_their_answer(tmp_path: Path) -> None:
    store = AskStore(tmp_path)

    def begin(asset: str) -> str:
        return store.begin(
            env="dev",
            kind="descriptions",
            person="ada",
            role=None,
            chat=None,
            given={"asset_id": asset},
            provider="own",
            model="m",
        )

    def found(asset: str | None) -> list[tuple[str, str]]:
        return [
            (ask.id, ask.state) for ask in store.suggestions("ada", "dev", "descriptions", asset, 9)
        ]

    sales, orders = begin("sales"), begin("orders")
    assert found(None) == [(orders, "working"), (sales, "working")]
    assert found("sales") == [(sales, "working")]
    # What was ready when someone stopped it is still there, and nobody waits for more.
    store.tell(sales, result={"columns": []})
    store.stop(sales)
    store.stop(orders)
    assert found(None) == [(sales, "stopped")]
    store.settle(sales, ["city", "day"], None)
    store.settle(sales, ["city"], "sales-1")
    assert store.settled(sales) == {"city": "sales-1", "day": None}
    store.end(sales, "stopped")
    store.tidy(keep_days=0)
    assert (found(None), store.settled(sales)) == ([], {})


def test_a_long_look_up_does_not_count_as_cut_off(
    viewer: TestClient, project: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Listing phlo's commands says nothing for as long as it takes."""

    async def slow(asking: Asking) -> dict[str, Any]:
        with asking.store._open() as db:
            db.execute("UPDATE asks SET touched_at = '2020-01-01T00:00:00+00:00'")
        for _ in range(500):
            now = asking.store.find(asking.id, None)
            if now is not None and now.state == "working":
                return {}
            await asyncio.sleep(0.01)  # reason: polls the store, which has no event
        raise AssertionError("It gave no sign of life.")

    monkeypatch.setattr(work, "_JOBS", {**work._JOBS, "chat": slow})
    monkeypatch.setattr(work, "_SIGN_OF_LIFE", 0.01)
    asks = "/api/v1/assistant/asks?env=dev"
    seen = viewer.post(asks, json={"kind": "chat", "text": "Hi"})
    for _ in range(200):
        [ask] = AskStore(project).recent("dev", 5)
        if ask.finished_at is not None:
            break
        time.sleep(0.05)  # reason: polls the store, as the page does
    assert (seen.status_code, ask.state, ask.why) == (202, "done", None)


def test_the_chat_goes_on_when_an_offer_was_done(
    viewer: TestClient, project: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(work, "_JOBS", {**work._JOBS, "chat": chat.answer})

    async def no_tables(_: Any) -> list[KnownTable]:
        return []

    async def no_assets(_: Any) -> dict[str, str]:
        return {}

    monkeypatch.setattr(chat, "known_tables", no_tables)
    monkeypatch.setattr(chat, "_assets", no_assets)
    asks = "/api/v1/assistant/asks?env=dev"
    model.replies = ["All is well."]
    waiting = kept.RequestStore(project)
    step = kept.Step.model_validate(
        {
            "number": 1,
            "action": "command_run",
            "title": "Run a command",
            "target": "ls",
            "area": "This computer",
            "arguments": {"command": "ls"},
            "ends": True,
            "sign_with": None,
            "secrets": [],
            "changes": [],
        }
    )
    waiting.add(
        kept.Request(
            id="a" * 32,
            title="Run a command",
            why="It helps.",
            asked_by="test:analyst",
            asked_name="Ana",
            through="chat",
            asked_at=datetime.now(UTC),
            state="running",
            steps=[step],
        ),
        None,
    )
    offer = {
        "kind": "request",
        "title": "Run a command",
        "why": "",
        "steps": [{"title": "Run a command", "target": "ls"}],
        "request": "a" * 32,
    }
    store = AskStore(project)
    first = store.begin(
        env="dev",
        kind="chat",
        person="test:analyst",
        role=None,
        chat="c1",
        given={"text": "Fix it"},
        provider="hosted",
        model="talker",
    )
    result = {"steps": [], "queries": [], "tables": [], "offers": [offer]}
    store.end(first, "done", said="Run this.", result=result)

    after = {"kind": "chat", "chat": "c1", "after": {"ask": first, "number": 0}}
    nothing = {**after, "after": {"ask": first, "number": 1}}
    assert viewer.post(asks, json=nothing).status_code == 404
    assert viewer.post(asks, json=after).status_code == 409

    def fail(one: kept.Request) -> None:
        one.steps[0].state, one.steps[0].said = "failed", "There is no ls."
        kept.end(one, "failed", None)

    waiting.change("a" * 32, fail)
    second = _finished(viewer, viewer.post(asks, json=after))
    assert (second["state"], second["why"]) == ("done", None)
    assert (second["goes_on"], second["text"]) == (True, "Run a command: ls: did not work")
    said = [turn.text for turn in model.asked[0].turns]
    assert "You offered: Run a command: ls. They pressed it. It is failed." in said[1]
    # What it said is an error, and a setting keeps those here.
    assert "did not work" in said[2] and "There is no ls." not in said[2]


def test_an_answer_about_rows_does_not_go_out_again_when_rows_may_not(
    viewer: TestClient, project: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    hello = work._JOBS["chat"]

    async def sees_rows(asking: Asking) -> dict[str, Any]:
        if asking.assistant.settings.show_rows and not asking.earlier:
            asking.show(ROWS)
        return await hello(asking)

    monkeypatch.setattr(work, "_JOBS", {**work._JOBS, "chat": sees_rows})
    model.replies = ["Bob lives in York.", "Yes, in York.", "I cannot say.", "Fine."]
    asks = "/api/v1/assistant/asks?env=dev"
    _configure(project, show_rows=True)
    first = _finished(viewer, viewer.post(asks, json={"kind": "chat", "text": "Where is Bob?"}))
    more = {"kind": "chat", "text": "Sure?", "chat": first["chat"]}
    second = _finished(viewer, viewer.post(asks, json=more))
    # It did not look at rows itself, and its answer repeats what is in them.
    assert second["shown"] == [ROWS]
    assert "York" in model.asked[1].turns[1].text

    _configure(project, show_rows=False)
    third = _finished(viewer, viewer.post(asks, json=more))
    turns = [turn.text for turn in model.asked[2].turns]
    assert [turns[0], turns[2], turns[4]] == ["Where is Bob?", "Sure?", "Sure?"]
    assert "York" not in " ".join(turns)
    assert third["shown"] == []
    _finished(viewer, viewer.post(asks, json=more))
    assert model.asked[3].turns[-2].text == "I cannot say."


def test_old_questions_go_when_nobody_asks_anything_new(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tidying.tidy(project)
    assert not (project / ".phlo" / "state" / "assistant").exists()
    store = AskStore(project)
    asked = {"env": "dev", "kind": "chat", "person": "ada", "role": None, "provider": "own"}
    store.begin(**asked, chat="c", given={"text": "Who is Bob?"}, model="m")
    # Also when nobody can ask any more.
    _configure(project, enabled=False, keep_days=1)
    tidying.tidy(project)
    assert store.chat("c", "ada")

    class Later(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return datetime.now(tz) + timedelta(days=2)

    monkeypatch.setattr("phlo.asks.datetime", Later)
    with authenticated_client("analyst"):
        for _ in range(100):
            if not store.chat("c", "ada"):
                return
            time.sleep(0.05)
    raise AssertionError("It is still there.")


def test_sql_needs_nobody_for_the_chat(
    viewer: TestClient, project: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def writes(asking: Asking) -> dict[str, Any]:
        await asking.ask("Write SQL.", [ModelTurn("person", asking.given["text"])])
        return {}

    monkeypatch.setattr(work, "_JOBS", {**work._JOBS, "sql": writes})
    monkeypatch.setenv("PHLO_ASSISTANT_KEY", "mine")
    monkeypatch.setenv("PHLO_ASSISTANT_CHAT_KEY", "theirs")
    asks = "/api/v1/assistant/asks?env=dev"
    model.replies = ["Hello.", "select 1", "select 1"]
    _finished(viewer, viewer.post(asks, json={"kind": "chat", "text": "Hi"}))
    _finished(viewer, viewer.post(asks, json={"kind": "sql", "text": "One"}))
    # Each key goes only to the company or server that it is for.
    assert model.went == [("https://hosted/v1", "theirs"), ("http://model/v1", "mine")]
    assert [question.model for question in model.asked] == ["talker", "words"]
    state = viewer.get("/api/v1/assistant?env=dev").json()
    assert (state["model"], state["where"], state["last"]["works"]) == (
        "words",
        "your own server",
        True,
    )
    assert (state["chat"]["model"], state["chat"]["where"], state["chat"]["last"]["works"]) == (
        "talker",
        "Hosted",
        True,
    )

    _configure(project, chat_provider="", chat_model="")
    state = viewer.get("/api/v1/assistant?env=dev").json()
    assert (state["ready"], state["chat"]) == (True, None)
    refused = viewer.post(asks, json={"kind": "chat", "text": "Hi"})
    assert refused.status_code == 409
    assert "needs a hosted model" in refused.text
    done = _finished(viewer, viewer.post(asks, json={"kind": "sql", "text": "One"}))
    assert done["state"] == "done"

    _configure(project, chat_provider="own")
    state = viewer.get("/api/v1/assistant?env=dev").json()
    assert (state["ready"], state["chat"]["ready"]) == (True, False)
    assert "needs a hosted model" in state["chat"]["why"]


def test_why_there_is_no_answer(viewer: TestClient, model: Model) -> None:
    model.replies = [
        ModelUnavailable("Nothing answers at http://model/v1."),
        RuntimeError("secret"),
    ]
    ask_it = {"kind": "chat", "text": "Hi"}
    now = _finished(viewer, viewer.post("/api/v1/assistant/asks?env=dev", json=ask_it))
    assert (now["state"], now["why"]) == ("failed", "Nothing answers at http://model/v1.")
    now = _finished(viewer, viewer.post("/api/v1/assistant/asks?env=dev", json=ask_it))
    assert "secret" not in now["why"]


@pytest.mark.parametrize(
    "body", [{"kind": "sql"}, {"kind": "explain"}, {"kind": "chat"}, {"kind": "test"}]
)
def test_a_question_needs_its_parts(viewer: TestClient, body: dict[str, Any]) -> None:
    assert viewer.post("/api/v1/assistant/asks?env=dev", json=body).status_code == 422


def test_admins_try_it_and_see_who_asked_what(
    project: Path, model: Model, regulated_api_boundary: None
) -> None:
    _configure(project, enabled=False)
    with authenticated_client("analyst") as client:
        for method, path in (("POST", "test"), ("GET", "record"), ("GET", "models")):
            answer = client.request(method, f"/api/v1/assistant/{path}?env=dev")
            assert answer.status_code == 403, path
    model.replies = ["Yes.", "Yes."]
    with authenticated_client("admin") as client:
        now = _finished(client, client.post("/api/v1/assistant/test?env=dev"))
        assert now["state"] == "done"
        now = _finished(client, client.post("/api/v1/assistant/test?env=dev", json={"chat": True}))
        assert (now["state"], now["model"]) == ("done", "talker")
        names = "/api/v1/assistant/models?env=dev"
        assert client.get(names).json()["items"] == ["one", "two"]
        assert client.get(f"{names}&chat=true").json()["items"] == ["talker"]
        (_, item) = client.get("/api/v1/assistant/record?env=dev").json()["items"]
    assert (item["person"], item["model"], item["read"]) == ("test:admin", "words", 100)
    assert item["sent"][0]["turns"] == [{"who": "person", "text": "Are you there?"}]


def test_a_key_that_is_needed(viewer: TestClient, model: Model) -> None:
    model.needs_key = True
    state = viewer.get("/api/v1/assistant?env=dev").json()
    assert (state["enabled"], state["ready"]) == (True, False)
    assert "Save it as PHLO_ASSISTANT_KEY" in state["why"]


# -- the whole way, from the chat to the lakehouse's computer -----------------------------------


@pytest.fixture
def admin(project: Path, model: Model, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def no_tables(_: Any) -> list[KnownTable]:
        return []

    async def no_assets(_: Any) -> dict[str, str]:
        return {}

    monkeypatch.setattr(work, "_JOBS", {**work._JOBS, "chat": chat.answer})
    monkeypatch.setattr(chat, "known_tables", no_tables)
    monkeypatch.setattr(chat, "_assets", no_assets)
    monkeypatch.setattr(operation_controls, "get_authorization_mode", lambda: "required")
    for name in ("api.v1_host_jobs", "actions.doing", "assistant.abilities"):
        monkeypatch.setattr(sys.modules[f"phlo_api.{name}"], "why_not_from_here", lambda *_: None)
    helper = hostjobs.HelperState(seen_at=datetime.now(UTC), version="1", process=1)
    hostjobs.write_private(project / hostjobs.RECORDS / "helper.json", helper.model_dump_json())
    with client_that_stays("admin") as client:
        yield client


ASKS = "/api/v1/assistant/asks?env=dev"
LIST = {"action": "table_list_create", "arguments": {"name": "Daily", "tables": ["orders"]}}


def test_the_chat_finds_an_action_and_offers_a_plan(admin: TestClient, model: Model) -> None:
    command = {"action": "command_run", "arguments": {"command": "ls"}}
    model.replies = [
        _call("look_at_phlo", name="table_list_create"),
        _plan(LIST, command),
        "Here.",
    ]
    done = _finished(admin, admin.post(ASKS, json={"kind": "chat", "text": "Get ready"}))
    # It knew of the action without a search.
    assert "\n- table_list_create: Keep a list of tables\n" in model.asked[0].task
    assert done["result"]["steps"][0]["kind"] == "offer"
    assert '"tables"' in model.seen
    # Nobody has to be asked for the environment.
    assert "It is for dev." in model.seen and '"env"' not in model.seen
    (offer,) = done["result"]["offers"]
    request = admin.get(f"/api/v1/action-requests/{offer['request']}").json()
    assert (request["state"], request["title"], request["through"]) == (
        "pending",
        "Get ready",
        "chat",
    )
    # The environment of the chat, which the model did not name.
    assert request["steps"][0]["arguments"]["env"] == "dev"

    decide = f"/api/v1/action-requests/{offer['request']}/decide"
    assert admin.post(decide, json={"decision": "reject", "reason": "Not now."}).status_code == 202
    model.replies = ["Fine."]
    after = {"kind": "chat", "chat": done["chat"], "after": {"ask": done["id"], "number": 0}}
    second = _finished(admin, admin.post(ASKS, json=after))
    assert second["text"] == "Get ready: they said no"
    assert "Why: Not now." in model.asked[-1].turns[-1].text


COMMAND = {"action": "command_run", "arguments": {"command": "phlo services restart"}}


def _restarted(admin: TestClient, project: Path, job_state: str | None) -> dict[str, Any]:
    """An answer whose command starts phlo again, as the page finds it afterwards."""
    ask_id = admin.post(ASKS, json=APPROVED).json()["id"]
    one = f"/api/v1/assistant/asks/{ask_id}?env=dev"
    for _ in range(600):
        offers = (admin.get(one).json()["result"] or {}).get("offers", [])
        if offers and offers[0]["request"]:
            request = admin.get(f"/api/v1/action-requests/{offers[0]['request']}").json()
            if request["steps"][0]["job"]:
                break
        # reason: the answer is written on a thread of its own, and this looks as the page does.
        time.sleep(0.05)

    async def stop() -> None:
        for task in requests._working:
            task.cancel()
        await work.cut_all_off()

    assert admin.portal is not None
    admin.portal.call(stop)
    if job_state is not None:
        job = hostjobs.find(project, request["steps"][0]["job"])
        assert job is not None
        job.state, job.finished_at = cast(Any, job_state), datetime.now(UTC) - timedelta(minutes=1)
        hostjobs.keep(project, job)
    return admin.get(one).json()


def _after_restart(cut: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "chat", "chat": cut["chat"], "after_restart": cut["id"]}


@pytest.mark.parametrize(("job", "told"), [("done", "phlo did it"), ("failed", "not all of it")])
def test_the_chat_goes_on_after_a_restart_that_it_caused(
    admin: TestClient, project: Path, model: Model, job: str, told: str
) -> None:
    model.replies = [_plan(COMMAND)]
    cut = _restarted(admin, project, job)
    assert (cut["state"], cut["why"]) == ("cut_off", None)
    model.replies = ["All is well."]
    done = _finished(admin, admin.post(ASKS, json=_after_restart(cut)))
    assert (done["said"], done["goes_on"], done["approve_all"]) == ("All is well.", True, True)
    heard = model.asked[-1].turns[-1].text
    assert heard.startswith("Sort it out") and "phlo started again" in heard and told in heard
    # Another window that was open gets the same answer, and the chat goes on once.
    assert admin.post(ASKS, json=_after_restart(cut)).json()["id"] == done["id"]
    assert len(admin.get(f"/api/v1/assistant/chats/{cut['chat']}?env=dev").json()["items"]) == 2

    model.replies = ["Yes."]
    _finished(admin, admin.post(ASKS, json={**APPROVED, "chat": cut["chat"], "text": "Sure?"}))
    said = [turn.text for turn in model.asked[-1].turns]
    assert said[0] == "Sort it out" and said[1].startswith("All is well.")
    assert "You offered: Get ready: phlo services restart" in said[1] and len(said) == 3


def test_an_answer_after_a_restart_stays_as_careful_as_the_one_before(
    admin: TestClient, project: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It forgot that it had read a web page and seen rows, and what depends on that."""
    model.replies = [_plan(COMMAND)]
    cut = _restarted(admin, project, "done")
    with AskStore(project)._open() as db:
        db.execute(
            "UPDATE asks SET shown = ?, said = 'Ann bought 3.' WHERE id = ?",
            (json.dumps([ROWS, WEB]), cut["id"]),
        )
    seen: list[list[str]] = []
    really = restarts.how_far_it_got

    async def look(acting: Any, restarted: Any) -> str:
        told = await really(acting, restarted)
        seen.append(acting.asking.shown)
        return told

    monkeypatch.setattr(restarts, "how_far_it_got", look)
    model.replies = ["All is well."]
    _finished(admin, admin.post(ASKS, json=_after_restart(cut)))
    assert {ROWS, WEB} <= set(seen[0])
    # Nobody turned show_rows on here, so what it had written about them is not repeated.
    assert "Ann bought 3." not in model.asked[-1].turns[-1].text


def test_two_pages_that_go_on_at_the_same_moment_get_one_answer(
    admin: TestClient, project: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    model.replies = [_plan(COMMAND)]
    cut = _restarted(admin, project, "done")
    model.replies = ["All is well."]
    first = _finished(admin, admin.post(ASKS, json=_after_restart(cut)))
    find, looks = AskStore.find, []

    def too_early(store: AskStore, ask: str, person: str | None) -> Any:
        looks.append(ask)
        return None if len(looks) == 1 else find(store, ask, person)

    monkeypatch.setattr(AskStore, "find", too_early)
    second = admin.post(ASKS, json=_after_restart(cut))
    assert (second.status_code, second.json()["id"]) == (202, first["id"])


def test_what_was_approved_is_not_done_a_second_time_after_a_restart(
    admin: TestClient, project: Path, model: Model
) -> None:
    model.replies = [_plan(COMMAND)]
    cut = _restarted(admin, project, "done")
    model.replies = [_plan(COMMAND), _plan(LIST), "Done."]
    done = _finished(admin, admin.post(ASKS, json=_after_restart(cut)))
    assert "so it was not done a second time" in model.seen
    assert [offer["title"] for offer in done["result"]["offers"]] == ["Get ready"]
    assert len(admin.get("/api/v1/action-requests").json()["items"]) == 2
    assert len(list(hostjobs.requests(project))) == 1


def test_a_person_looks_when_nobody_knows_whether_it_was_done(
    admin: TestClient, project: Path, model: Model
) -> None:
    model.replies = [_plan(COMMAND)]
    cut = _restarted(admin, project, None)
    request = cut["result"]["offers"][0]["request"]

    def lose(one: kept.Request) -> None:
        one.steps[0].state, one.steps[0].said, one.steps[0].job = "failed", kept.CUT_OFF, None
        kept.end(one, "failed", None)

    kept.RequestStore(project).change(request, lose)
    model.replies = [_plan(COMMAND), "Look at it."]
    done = _finished(admin, admin.post(ASKS, json=_after_restart(cut)))
    (offer,) = done["result"]["offers"]
    again = admin.get(f"/api/v1/action-requests/{offer['request']}").json()
    assert (again["state"], again["id"] == request) == ("pending", False)
    assert "cannot tell whether it was done" in model.seen


def test_the_steps_after_a_restart_are_done_without_another_yes(
    admin: TestClient, project: Path, model: Model
) -> None:
    model.replies = [_plan(COMMAND, LIST)]
    cut = _restarted(admin, project, "done")
    path = f"/api/v1/action-requests/{cut['result']['offers'][0]['request']}"
    now = admin.get(path).json()
    assert (now["state"], now["interrupted"]) == ("paused", True)
    decide = {"decision": "go_on"}
    other = {"X-Test-Subject": "test:someone-else"}
    assert admin.post(f"{path}/decide", json=decide, headers=other).status_code == 403
    model.replies = ["Both are done."]
    _finished(admin, admin.post(ASKS, json=_after_restart(cut)))
    now = admin.get(path).json()
    assert (now["state"], now["interrupted"]) == ("done", False)
    assert [step["state"] for step in now["steps"]] == ["done", "done"]
    assert admin.post(f"{path}/decide", json=decide).status_code == 409


def test_what_was_offered_before_a_restart_still_stands(
    admin: TestClient, project: Path, model: Model
) -> None:
    store = AskStore(project)
    asked = {
        "steps": [LIST],
        "title": None,
        "why": "It helps.",
        "through": "chat",
        "wait": False,
        "key": "chat-1",
    }
    offer = {"kind": "request", "title": "Keep a list", "why": "It helps.", "request": None}
    offer |= {"steps": [{"title": "Keep a list", "target": "Daily"}], "asked": asked}
    ask_id = store.begin(
        env="dev",
        kind="chat",
        person="test:admin",
        role=None,
        chat="c1",
        given={"text": "Keep my list"},
        provider="hosted",
        model="talker",
    )
    steps = [{"kind": "table", "text": "What orders is"}]
    store.tell(ask_id, result={"offers": [{**offer, "written_for": {}}], "steps": steps})
    store.cut_off(ask_id, said="I looked.")
    model.replies = ["Press it."]
    cut = admin.get(f"/api/v1/assistant/asks/{ask_id}?env=dev").json()
    done = _finished(admin, admin.post(ASKS, json=_after_restart(cut)))
    (kept_offer,) = done["result"]["offers"]
    waiting = admin.get(f"/api/v1/action-requests/{kept_offer['request']}").json()
    assert (waiting["state"], waiting["steps"][0]["arguments"]["name"]) == ("pending", "Daily")
    heard = model.asked[-1].turns[-1].text
    assert "What orders is" in heard and "I looked." in heard and "it still stands" in heard


@pytest.mark.parametrize(
    ("kind", "stopped", "state"),
    [("chat", False, "cut_off"), ("chat", True, "stopped"), ("sql", False, "failed")],
)
@pytest.mark.parametrize("told", [True, False])
def test_what_a_stopped_api_leaves_behind(
    project: Path, monkeypatch: pytest.MonkeyPatch, kind: str, stopped: bool, state: str, told: bool
) -> None:
    store = AskStore(project)
    ask_id = store.begin(
        env="dev",
        kind=kind,
        person="ada",
        role=None,
        chat="c1",
        given={"text": "?"},
        provider="own",
        model="words",
    )
    if stopped:
        store.stop(ask_id)
    if told:
        store.cut_off(ask_id, said="Half")
    else:
        # Nothing was written down when it was killed.
        monkeypatch.setattr("phlo.asks._ALIVE", timedelta(seconds=-1))
    found = store.find(ask_id, "ada")
    assert found is not None
    assert (found.state, bool(found.why)) == (state, state == "failed")
    # Whoever stops it now does not want it to go on.
    if state == "cut_off" and told:
        store.stop(ask_id)
        found = store.find(ask_id, "ada")
        assert found is not None and found.state == "stopped"


def test_a_question_that_is_sent_again_is_asked_once(admin: TestClient, model: Model) -> None:
    model.replies = ["Hello."]
    body = {"kind": "chat", "text": "Hi", "id": "a" * 32}
    first = _finished(admin, admin.post(ASKS, json=body))
    again = admin.post(ASKS, json=body)
    assert (again.status_code, again.json()["said"], len(model.asked)) == (202, "Hello.", 1)
    assert first["id"] == "a" * 32
    theirs = admin.post(ASKS, json=body, headers={"X-Test-Subject": "test:someone-else"})
    assert theirs.status_code == 409


def _wants_the_web(project: Path) -> tuple[str, AskStore]:
    """An answer that waits for someone to read what it would look up."""
    store = AskStore(project)
    first = store.begin(
        env="dev",
        kind="chat",
        person="test:admin",
        role=None,
        chat="c1",
        given={"text": "Build it"},
        provider="hosted",
        model="talker",
    )
    offer = {"kind": "web", "question": "How does it page?", "done": False, "dismissed": False}
    store.end(first, "done", said="I need this.", result={"offers": [offer]}, shown=["a few rows"])
    return first, store


def test_a_question_that_someone_read_goes_out_once(
    admin: TestClient, project: Path, model: Model
) -> None:
    first, _ = _wants_the_web(project)
    after = {"kind": "chat", "chat": "c1", "after": {"ask": first, "number": 0}}
    model.replies = ["With `skip`."]
    done = _finished(admin, admin.post(ASKS, json=after))
    assert (done["text"], done["said"]) == ("Look up on the web: How does it page?", "With `skip`.")
    searched, answered = model.asked
    assert [turn.text for turn in searched.turns] == ["How does it page?"]
    assert "It pages by `skip`." in answered.turns[-1].text
    assert admin.post(ASKS, json=after).status_code == 409


def test_a_program_cannot_send_a_question_out(
    admin: TestClient, project: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, store = _wants_the_web(project)
    after = {"kind": "chat", "chat": "c1", "after": {"ask": first, "number": 0}}

    def refuse(_: object) -> None:
        raise ForbiddenError("Only a person can decide about this.")

    monkeypatch.setattr(v1_assistant, "require_person", refuse)
    assert admin.post(ASKS, json=after).status_code == 403
    found = store.find(first, None)
    assert found is not None and found.result is not None
    assert (found.result["offers"][0]["done"], model.asked) == (False, [])


def test_a_question_that_could_not_be_sent_can_be_sent_again(
    admin: TestClient, project: Path, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, _ = _wants_the_web(project)
    after = {"kind": "chat", "chat": "c1", "after": {"ask": first, "number": 0}}
    with monkeypatch.context() as busy:
        busy.setattr(v1_assistant, "_MOST_AT_ONCE", 0)
        assert "being answered already" in admin.post(ASKS, json=after).text
    model.replies = ["With `skip`."]
    assert _finished(admin, admin.post(ASKS, json=after))["said"] == "With `skip`."


def test_a_question_that_someone_does_not_want_out_stays_here(
    admin: TestClient, project: Path, model: Model
) -> None:
    first, store = _wants_the_web(project)
    offer = f"/api/v1/assistant/asks/{first}/offers/0"
    assert admin.post(f"{offer}/do?env=dev", json={}).status_code == 409
    said = admin.post(f"{offer}/dismiss?env=dev")
    assert said.json()["result"]["offers"][0]["dismissed"] is True
    after = {"kind": "chat", "chat": "c1", "after": {"ask": first, "number": 0}}
    assert admin.post(ASKS, json=after).status_code == 409
    assert model.asked == []


def test_the_chat_does_at_once_what_the_project_lets_it(
    admin: TestClient, project: Path, model: Model
) -> None:
    _configure(project)
    text = json.loads((project / "phlo.yaml").read_text())
    levels = {"actions": {"table_list_create": "auto", "command_run": "never"}}
    (project / "phlo.yaml").write_text(json.dumps({**text, "agents": levels}))
    never = {"action": "command_run", "arguments": {"command": "ls"}}
    model.replies = [_plan(LIST), _plan(never), "I saved it."]
    done = _finished(admin, admin.post(ASKS, json={"kind": "chat", "text": "Save my list"}))
    (offer,) = done["result"]["offers"]
    request = admin.get(f"/api/v1/action-requests/{offer['request']}").json()
    assert (request["state"], request["by_itself"]) == ("done", True)
    assert "without asking, so it was done." in model.seen
    assert "never lets an agent do this" in model.seen
    # What it answered may hold anything, and a setting keeps that here.
    assert "What it said is not shown to you." in model.seen


APPROVED = {"kind": "chat", "text": "Sort it out", "approve_all": True}


def test_the_chat_does_everything_once_all_is_approved(admin: TestClient, model: Model) -> None:
    remove = {
        "action": "table_list_delete",
        "arguments": {"list_id": {"$ref": "1.id"}},
    }
    model.replies = [_plan(LIST, remove), "I did both."]
    done = _finished(admin, admin.post(ASKS, json=APPROVED))
    assert (done["approve_all"], done["said"]) == (True, "I did both.")
    (offer,) = done["result"]["offers"]
    request = admin.get(f"/api/v1/action-requests/{offer['request']}").json()
    assert (request["state"], request["by_itself"], request["ahead"]) == ("done", False, True)
    assert request["decided_name"]
    # A step that ends something does not stop it.
    assert [step["state"] for step in request["steps"]] == ["done", "done"]
    assert "approved all actions of this chat, so it was done." in model.seen
    assert "Nothing happens until the person presses the button" not in model.seen


def test_the_chat_asks_for_every_action_unless_told_otherwise(
    admin: TestClient, model: Model
) -> None:
    model.replies = [_plan(LIST), "Press it."]
    done = _finished(admin, admin.post(ASKS, json={**APPROVED, "approve_all": False}))
    (offer,) = done["result"]["offers"]
    request = admin.get(f"/api/v1/action-requests/{offer['request']}").json()
    assert (done["approve_all"], request["state"], request["ahead"]) == (False, "pending", False)
    assert "Nothing happens until the person presses the button" in model.seen


def test_a_password_still_waits_for_the_person(admin: TestClient, model: Model) -> None:
    secret = {"action": "secrets.set", "arguments": {"name": "KEY"}}
    model.replies = [_plan(secret), _plan(LIST), "One waits for you."]
    done = _finished(admin, admin.post(ASKS, json=APPROVED))
    states = [
        admin.get(f"/api/v1/action-requests/{offer['request']}").json()["state"]
        for offer in done["result"]["offers"]
    ]
    assert states == ["pending", "done"]
    assert "This one waits for the person." in model.seen


def test_stopping_the_answer_stops_what_it_does(admin: TestClient, model: Model) -> None:
    command = {"action": "command_run", "arguments": {"command": "ls"}}
    model.replies = [_plan(command, LIST), "Never said."]
    ask_id = admin.post(ASKS, json=APPROVED).json()["id"]
    one = f"/api/v1/assistant/asks/{ask_id}?env=dev"
    for _ in range(100):
        now = admin.get(one).json()
        offers = (now["result"] or {}).get("offers", [])
        if offers and offers[0]["request"]:
            break
        # reason: the answer is written on a thread of its own, and this looks as the page does.
        time.sleep(0.05)
    assert admin.delete(one).status_code < 300
    for _ in range(100):
        now = admin.get(one).json()
        request = admin.get(f"/api/v1/action-requests/{offers[0]['request']}").json()
        if request["reason"] == "The chat was stopped.":
            break
        # reason: the answer is written on a thread of its own, and this looks as the page does.
        time.sleep(0.05)
    assert now["result"]["offers"][0]["request"] == request["id"]
    assert (request["state"], request["steps"][1]["state"]) == ("running", "waiting")


def test_never_stays_never_when_all_is_approved(
    admin: TestClient, project: Path, model: Model
) -> None:
    text = json.loads((project / "phlo.yaml").read_text())
    levels = {"actions": {"table_list_create": "never"}}
    (project / "phlo.yaml").write_text(json.dumps({**text, "agents": levels}))
    model.replies = [_plan(LIST), "I may not."]
    done = _finished(admin, admin.post(ASKS, json=APPROVED))
    assert done["result"]["offers"] == []
    assert "never lets an agent do this" in model.seen


def test_only_a_person_can_approve_all(
    admin: TestClient, model: Model, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_: object) -> None:
        raise ForbiddenError("Only a person can decide about this.")

    monkeypatch.setattr(v1_assistant, "require_person", refuse)
    assert admin.post(ASKS, json=APPROVED).status_code == 403
    assert admin.post(ASKS, json={**APPROVED, "kind": "sql"}).status_code == 422
    assert model.asked == []


def test_the_web_does_not_end_the_approval(admin: TestClient, project: Path, model: Model) -> None:
    _configure(
        project, search_web=True, show_rows=True, show_logs=True, show_files=True, show_errors=True
    )
    look = _call("read_with_action", action="table_lists", arguments="{}")
    model.replies = [look, (_on_the_web(),), _plan(LIST), "Done."]
    first = _finished(admin, admin.post(ASKS, json=APPROVED))
    # It has seen data by then, and still nobody has to read the question.
    assert {"a few rows", "pages on the web"} <= set(first["shown"])
    monthly = {**LIST, "arguments": {"name": "Monthly", "tables": ["a"]}}
    model.replies = [_plan(monthly), "Done."]
    second = _finished(admin, admin.post(ASKS, json={**APPROVED, "chat": first["chat"]}))
    for answer in (first, second):
        (offer,) = answer["result"]["offers"]
        request = admin.get(f"/api/v1/action-requests/{offer['request']}").json()
        assert (request["state"], request["ahead"]) == ("done", True)


def test_the_chat_hears_that_what_it_did_at_once_did_not_work(
    admin: TestClient, project: Path, model: Model
) -> None:
    _configure(project)
    text = json.loads((project / "phlo.yaml").read_text())
    levels = {"actions": {"table_list_create": "auto"}}
    (project / "phlo.yaml").write_text(json.dumps({**text, "agents": levels}))
    model.replies = [_plan(LIST, LIST), "It did not all work."]
    done = _finished(admin, admin.post(ASKS, json={"kind": "chat", "text": "Save my list"}))
    (offer,) = done["result"]["offers"]
    request = admin.get(f"/api/v1/action-requests/{offer['request']}").json()
    assert (request["state"], request["steps"][1]["state"]) == ("failed", "failed")
    assert "without asking, but not all of it worked." in model.seen
    assert "without asking, so it was done." not in model.seen


def test_only_who_shows_everything_lets_the_chat_read_with_any_action(
    admin: TestClient, project: Path, model: Model
) -> None:
    read = _call("read_with_action", action="table_lists", arguments="{}")
    model.replies = [read, "So."]
    _finished(admin, admin.post(ASKS, json={"kind": "chat", "text": "Which lists?"}))
    assert "There is no such tool." in model.seen
    _configure(project, show_rows=True, show_errors=True, show_logs=True)
    model.replies = [read, "So."]
    done = _finished(admin, admin.post(ASKS, json={"kind": "chat", "text": "Which lists?"}))
    assert ROWS in done["shown"]
    assert "items" in model.asked[-1].turns[-1].text
