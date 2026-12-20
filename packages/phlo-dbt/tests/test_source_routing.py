"""dbt sources pinned to the lakehouse catalog read the run's branch."""

from __future__ import annotations

from pathlib import Path

import pytest
from phlo.exceptions import PhloConfigError

from phlo_dbt.source_routing import MACRO, MACRO_FILE, ensure_source_routing


def _project(tmp_path: Path, macro_paths: str | None = None) -> Path:
    config = "name: p\nprofile: phlo\n"
    if macro_paths:
        config += f"macro-paths: {macro_paths}\n"
    (tmp_path / "dbt_project.yml").write_text(config, encoding="utf-8")
    return tmp_path


def test_the_routing_macro_is_kept_in_the_project(tmp_path):
    project = _project(tmp_path)
    assert ensure_source_routing(project) is True
    managed = project / "macros" / MACRO_FILE
    assert managed.read_text(encoding="utf-8") == MACRO
    managed.write_text("stale", encoding="utf-8")
    ensure_source_routing(project)
    assert managed.read_text(encoding="utf-8") == MACRO


def test_the_macro_goes_in_the_project_s_first_macro_path(tmp_path):
    project = _project(tmp_path, '["dbt_macros", "more"]')
    ensure_source_routing(project)
    assert (project / "dbt_macros" / MACRO_FILE).is_file()


def test_a_project_with_its_own_source_macro_keeps_it(tmp_path):
    project = _project(tmp_path)
    own = project / "macros" / "source.sql"
    own.parent.mkdir()
    own.write_text("{% macro source(source_name, table_name) %}{% endmacro %}\n")
    (project / "macros" / MACRO_FILE).parent.mkdir()
    (project / "macros" / MACRO_FILE).write_text(MACRO)

    assert ensure_source_routing(project, required=True) is True
    # Two source macros would fail dbt's parse.
    assert not (project / "macros" / MACRO_FILE).exists()


def test_a_branch_run_fails_when_the_macro_cannot_be_written(tmp_path, monkeypatch):
    project = _project(tmp_path)

    def refuse(self, *args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr(Path, "write_text", refuse)
    assert ensure_source_routing(project) is False
    with pytest.raises(PhloConfigError, match="published tables"):
        ensure_source_routing(project, required=True)


def test_the_macro_only_reroutes_sources_on_the_lakehouse_catalog():
    assert "builtins.source(source_name, table_name)" in MACRO
    assert "var('phlo_lakehouse_catalog', none)" in MACRO
    assert "relation.database == lakehouse and target.database != lakehouse" in MACRO


def test_built_relations_are_the_runs_output_tables(tmp_path):
    import json

    from phlo_dbt.evidence import built_relations

    (tmp_path / "run_results.json").write_text(
        json.dumps(
            {
                "results": [
                    {
                        "unique_id": "model.p.stg_events",
                        "status": "success",
                        "relation_name": '"iceberg_pipeline-run-x"."raw"."stg_events"',
                    },
                    {
                        "unique_id": "seed.p.codes",
                        "status": "success",
                        "relation_name": "raw.codes",
                    },
                    {"unique_id": "model.p.broken", "status": "error", "relation_name": "raw.b"},
                    {"unique_id": "test.p.not_null", "status": "pass", "relation_name": None},
                ]
            }
        )
    )

    resources = built_relations(tmp_path, "project")

    assert [(r["table_name"], r["catalog"]) for r in resources] == [
        ("raw.stg_events", "iceberg_pipeline-run-x"),
        ("raw.codes", None),
    ]
    assert resources[0]["resource_identity"]["resource_id"] == "raw.stg_events"
    assert built_relations(tmp_path / "missing", "project") == []
