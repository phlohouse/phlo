"""What is found in a project before it moves to another stack."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from phlo.exceptions import PhloCapabilitySetupError, PhloConfigError
from phlo.operations import stack_checks
from phlo.operations.stack_checks import change_tracking_problems, sql_problems

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from phlo.capabilities.change_merge import ChangeMergePolicy


def _sql(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_problems_come_from_the_projects_own_sql_and_its_policies(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\n"
        "access_policies:\n"
        "  - table: raw.orders\n"
        "    users: [analyst]\n"
        "    column_masks: {email: \"'***'\", day: \"strftime(day, '%Y')\"}\n"
        "    row_filter: \"list_contains(['a'], region)\"\n"
    )
    _sql(tmp_path, "domains/a.sql", "select strftime(at, '%Y') from t")
    _sql(tmp_path, "domains/b.sql", "select a || b from t")
    _sql(tmp_path, "domains/fine.sql", "select a from t")
    for generated in ("dbt/target", "dbt/dbt_packages", ".venv/lib", ".phlo"):
        _sql(tmp_path, f"{generated}/x.sql", "select strftime(at, '%Y') from t")

    found = sql_problems(tmp_path, read="duckdb", write="trino")
    named = {problem.text.split(":")[0]: problem.certain for problem in found}
    assert named["domains/a.sql"] is True
    assert named["domains/b.sql"] is False
    assert named["phlo.yaml, mask of raw.orders.day"] is True
    assert named["phlo.yaml, row filter of raw.orders"] is True
    assert "domains/fine.sql" not in named
    assert not any("x.sql" in name for name in named)
    assert sql_problems(tmp_path, read="trino", write="trino") == []


def test_the_types_in_the_lake_are_part_of_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\n"
        "access_policies:\n"
        "  - {table: raw.orders, users: [analyst], row_filter: \"day >= '2026-01-01'\"}\n"
    )
    _sql(tmp_path, "domains/a.sql", "select day + 1 from raw.orders")

    async def columns(*_: Any) -> dict[str, dict[str, str]]:
        return {"raw.orders": {"day": "DATE"}}

    engine = SimpleNamespace(engine=SimpleNamespace(sql_dialect="duckdb"), scope="lake")
    monkeypatch.setattr("phlo.semantic.run.resolve_semantic_engine", lambda: engine)
    monkeypatch.setattr("phlo.capabilities.catalog_columns.list_columns", columns)

    found = sql_problems(tmp_path, read="duckdb", write="trino")
    assert [problem.text.split(":")[0] for problem in found] == [
        "domains/a.sql",
        "phlo.yaml, row filter of raw.orders",
    ]
    # Another engine's types say nothing about this SQL.
    engine.engine.sql_dialect = "trino"
    assert sql_problems(tmp_path, read="duckdb", write="trino") == []


def test_change_tracking_the_store_cannot_do_is_named_per_asset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_store: object, policy: ChangeMergePolicy) -> None:
        if policy.soft_delete:
            raise PhloConfigError(message="no soft deletes here")

    monkeypatch.setattr("phlo.capabilities.change_merge.require_change_merge_support", refuse)
    assets = [
        SimpleNamespace(key="plain", metadata={}),
        SimpleNamespace(key="fine", metadata={"change_tracking": {"change_detection": True}}),
        SimpleNamespace(key="deletes", metadata={"change_tracking": {"soft_delete": True}}),
    ]
    (problem,) = change_tracking_problems(object(), assets)
    assert problem.startswith("deletes uses change_tracking")


def test_only_the_selected_providers_views_are_built(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.operations.stack_copy import build_views
    from phlo.plugins.base.plugin import PluginMetadata
    from phlo.plugins.base.transformation_provider import BuiltView, TransformationProviderPlugin

    class Provider(TransformationProviderPlugin):
        def __init__(self, name: str, *, builds: bool) -> None:
            self.name, self.builds = name, builds

        @property
        def metadata(self) -> PluginMetadata:
            return PluginMetadata(name=self.name, version="1")

        def get_asset_retriever(self):
            return list

        def get_view_builder(self):
            return (lambda: [BuiltView(self.name)]) if self.builds else None

    providers = [Provider("one", builds=True), Provider("two", builds=True)]
    providers.append(Provider("three", builds=False))
    monkeypatch.setattr(
        "phlo.plugins.discovery._plugin_loading.discover_plugins",
        lambda **_options: {"transformation_provider": providers},
    )
    selected = "phlo.config.transformation.active_transformation_provider"
    monkeypatch.setattr(selected, lambda: "two")
    assert [view["name"] for view in build_views()] == ["two"]
    monkeypatch.setattr(selected, lambda: None)
    assert [view["name"] for view in build_views()] == ["one", "two"]


def test_the_copy_runs_beside_the_stores_and_not_beside_opt_in_services(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from phlo.operations.stack_move import ProjectCommands

    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services:\n"
        "  runner: {depends_on: {database: {}}}\n"
        "  database: {image: a}\n  catalogue: {image: b}\n  scheduler: {image: c}\n"
        "  reader: {image: d, profiles: [reader]}\n"
    )
    category = {"database": "core", "catalogue": "core", "scheduler": "orchestration"}
    category |= {"reader": "core", "not-rendered": "core", "runner": "orchestration"}
    listed = {"data": [{"name": name, "category": kind} for name, kind in category.items()]}
    ran: list[tuple[str, ...]] = []

    def phlo(*args: str) -> str:
        ran.append(args)
        return json.dumps(listed)

    commands = ProjectCommands(tmp_path, "uv")
    monkeypatch.setattr(commands, "phlo", phlo)
    monkeypatch.setattr(
        commands,
        "_stack",
        SimpleNamespace(run_oneoff=lambda *_args: SimpleNamespace(returncode=0)),
    )
    commands.run_beside("runner", ["phlo", "copy"])
    assert ran[-1] == (
        "services",
        "start",
        "--ready-timeout",
        "300",
        "--service",
        "catalogue",
        "--service",
        "database",
    )


def test_pipelines_are_loaded_without_the_engines_that_build_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\nenv: {PHLO_DOMAINS_PATH: jobs}\n")
    _sql(tmp_path, "jobs/ingest.py", "from pathlib import Path\nPath('loaded').touch()\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_DOMAINS_PATH", raising=False)

    def no_engine() -> None:
        raise PhloCapabilitySetupError("transform", "the engine is missing", required=True)

    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", no_engine)
    monkeypatch.setattr("phlo.capabilities.resolver.resolve_capability", lambda _family: None)
    assert stack_checks.unsupported_policies(tmp_path) == ["No table store is selected"]
    assert (tmp_path / "loaded").exists()
