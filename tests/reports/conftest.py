"""A project with reports, a small renderer of them and a real DuckDB that holds its tables."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import duckdb
import pytest

from phlo.capabilities import AssetSpec, QueryEngineSpec, QueryRows, ReportRendererSpec
from phlo.capabilities.registry import (
    clear_capabilities,
    get_capability_registry,
    register_capability,
)
from phlo.capabilities.report_renderers import RenderedReport, ReportInvalid, ReportOutline
from phlo.capabilities.runtime import RuntimeRouting
from phlo.capabilities.specs import RunSpec
from phlo.reports import builds as built

if TYPE_CHECKING:
    from pathlib import Path

TODAY = datetime(2026, 1, 2, 9, tzinfo=UTC)


class Engine:
    """DuckDB as an orchestrator has it: it reads as phlo, and hides nothing."""

    def __init__(self, connection: Any, ref: str | None = None) -> None:
        self.connection, self.ref = connection, ref

    def for_ref(self, ref: str) -> Engine:
        return Engine(self.connection, ref)

    def is_nan(self, expression: str) -> str:
        return f"isnan({expression})"

    def query(self, sql: str) -> QueryRows:
        cursor = self.connection.cursor()
        cursor.execute(sql)
        return QueryRows(
            [item[0] for item in cursor.description],
            [str(item[1]) for item in cursor.description],
            cursor.fetchall(),
        )


class Renderer:
    """A format with a title in its first line and each query on a line of its own."""

    guide = "Start with a title."

    def outline(self, path: Path, text: str, *, root: Path) -> ReportOutline:
        first, *rest = text.splitlines() or [""]
        if not first.startswith("# "):
            raise ReportInvalid("Start with a title")
        queries = dict(line[2:].split(": ", 1) for line in rest if line.startswith("> "))
        values = dict(line[2:].split("=", 1) for line in rest if line.startswith("$ "))
        return ReportOutline(first[2:], queries, values)

    def render(self, path, text, *, root, values, run, sources) -> RenderedReport:
        outline = self.outline(path, text, root=root)
        drawn = [
            f"{name}={[tuple(row) for row in run(name, sql, {**outline.parameters, **values}).rows]}"
            for name, sql in outline.queries.items()
        ]
        return RenderedReport("\n".join([outline.title, *drawn, f"from {sorted(sources())}"]))

    def pdf(self, html: str) -> bytes:
        return b"%PDF " + html.encode()

    def starter(self, title: str, sql: str) -> str:
        return f"# {title}\n> rows: {re.sub(chr(10), ' ', sql)}\n"


class Project:
    """What a test does to the project, and what came of it."""

    def __init__(self, root: Path, connection: Any) -> None:
        self.root, self.sql = root, connection.execute
        self.loads: dict[str, datetime] = {}

    def settings(self, text: str) -> None:
        (self.root / "phlo.yaml").write_text(f"name: shop\n{text}", encoding="utf-8")

    def report(self, name: str, text: str, settings: str | None = None) -> None:
        (self.root / "domains/shared/reports").mkdir(parents=True, exist_ok=True)
        (self.root / "domains/shared/reports" / f"{name}.md").write_text(text, encoding="utf-8")
        if settings is not None:
            (self.root / "domains/shared/reports" / f"{name}.yml").write_text(
                settings, encoding="utf-8"
            )

    def table(self, relation: str) -> None:
        register_capability(
            "asset",
            AssetSpec(
                key=relation.rpartition(".")[2],
                group="marts",
                description=None,
                metadata={"phlo/relation": relation},
                run=RunSpec(fn=lambda _: []),
            ),
        )

    def asset(self, name: str) -> AssetSpec:
        others = [
            spec
            for spec in get_capability_registry().list("asset")
            if "phlo/report" not in spec.metadata
        ]
        clear_capabilities("asset")
        for spec in others:
            register_capability("asset", spec)
        built.register_report_assets(self.root)
        specs = {spec.key: spec for spec in get_capability_registry().list("asset")}
        return specs[built.asset_name(name)]

    def build(self, name: str, run_id: str = "run-1", **tags: str) -> str:
        """Run the report's asset, and return the page that people see after it."""
        said: list[str] = []
        runtime = SimpleNamespace(
            routing=RuntimeRouting(run_id=run_id),
            resources={},
            tags=tags,
            partition_key=None,
            logger=SimpleNamespace(warning=said.append, info=said.append),
        )
        list(self.asset(name).run.fn(runtime))
        current = built.current_build(self.root, name)
        return current.page.read_text(encoding="utf-8") if current else ""


@pytest.fixture
def project(tmp_path, monkeypatch):
    registry = get_capability_registry()
    families = (
        "asset",
        "query_engine",
        "read_only_query",
        "report_renderer",
        "authorization_policy_backend",
    )
    previous = {family: registry.list(family) for family in families}
    for family in families:
        clear_capabilities(family)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    connection = duckdb.connect()
    connection.execute("create schema marts")
    connection.execute(
        "create table marts.sales as select * from (values "
        "('Leeds', 'ann@example.com', 7.5), ('Bath', 'bob@example.com', 3)) t(city, email, paid)"
    )
    register_capability("query_engine", QueryEngineSpec(name="duckdb", provider=Engine(connection)))
    register_capability("report_renderer", ReportRendererSpec(name="lines", provider=Renderer()))
    project = Project(tmp_path, connection)
    project.settings("")
    monkeypatch.setattr(built, "_newest_loads", lambda _assets: project.loads)
    yield project
    connection.close()
    for family, specs in previous.items():
        clear_capabilities(family)
        for spec in specs:
            register_capability(family, spec)
