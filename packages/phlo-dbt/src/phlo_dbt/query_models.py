"""Turn a query into a dbt model of the project.

The model belongs in ``workflows/transforms/dbt/models/queries/<name>.sql`` with
a small ``.yml`` describing where it came from. Tables the SQL reads become
``ref()`` when dbt builds them and ``source()`` otherwise, so the model keeps its
lineage and is built again when they change. A table that no dbt source declares gets
a source of its own next to the model. Nothing is overwritten: an
existing model of the same name is a conflict.

This module imports only sqlglot and PyYAML, never dbt itself, so the Phlo API
can plan a promotion without loading dbt.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from phlo.capabilities.model_promotion import (
    ModelPromotionConflict,
    ModelPromotionInvalid,
    PromotedFile,
)
from phlo.capabilities.read_only_query import unreadable_sql
from phlo.config.project import get_project_name_from_config
from phlo.sql_changes import is_cte
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

from phlo_dbt.scaffold import DBT_ROOT

NEW_MODELS = f"{DBT_ROOT}/models/queries"
# What dbt would read as a template, in a query that somebody wrote as SQL.
_TEMPLATE = re.compile(r"\{[{%#]")
# A name that can stand in a template of dbt as it is.
_PLAIN = re.compile(r"[a-z0-9_$ -]+")
_OF_THE_ENGINE = {"information_schema", "pg_catalog", "system"}
_MODEL = re.compile(r"^[a-z_][a-z0-9_]{0,63}$")


def _models(project: Path) -> set[str]:
    root = project / DBT_ROOT / "models"
    return {file.stem for file in root.rglob("*.sql")} if root.is_dir() else set()


def _built(project: Path) -> tuple[dict[tuple[str, str], str], set[str]]:
    """What dbt's manifest says it builds: (schema, table) -> ref, and the names in it."""
    try:
        manifest = json.loads((project / DBT_ROOT / "target/manifest.json").read_text())
        nodes = [node for node in manifest["nodes"].values() if node.get("relation_name")]
    except (OSError, ValueError, KeyError, AttributeError):
        return {}, set()
    refs: dict[tuple[str, str], str] = {}
    for node in nodes:
        if node.get("resource_type") in {"model", "seed", "snapshot"}:
            version = node.get("version")
            which = "" if version is None else f", v={version!r}"
            table = (str(node["schema"]).lower(), str(node.get("alias") or node["name"]).lower())
            refs[table] = f"{{{{ ref('{node['name']}'{which}) }}}}"
    return refs, {Path(str(node.get("original_file_path"))).stem for node in nodes}


def _sources(project: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """(schema, table) -> (source name, table name) from dbt source declarations.

    Without the ones that phlo wrote for a single model, which go when that model goes.
    """
    found: dict[tuple[str, str], tuple[str, str]] = {}
    root = project / DBT_ROOT / "models"
    if not root.is_dir():
        return found
    for file in [*root.rglob("*.yml"), *root.rglob("*.yaml")]:
        try:
            data: Any = load_yaml(file.read_text())
        except (OSError, yaml.YAMLError):
            continue
        for source in (data or {}).get("sources", []) if isinstance(data, dict) else []:
            if not isinstance(source, dict) or not isinstance(source.get("name"), str):
                continue
            schema = str(source.get("schema") or source["name"]).lower()
            if source["name"].lower() == _own_source(file.stem, schema):
                continue
            for table in source.get("tables") or []:
                if isinstance(table, dict) and isinstance(table.get("name"), str):
                    identifier = str(table.get("identifier") or table["name"]).lower()
                    found[(schema, identifier)] = (source["name"], table["name"])
    return found


def _own_source(model: str, schema: str) -> str:
    """The name of the dbt source with the tables of ``schema`` that only ``model`` declares."""
    return f"{model}_{schema}".lower()


def render_model(
    project: Path, model: str, sql: str, catalog: str, dialect: str
) -> tuple[str, dict[str, set[str]]]:
    """Rewrite table references for dbt.

    Returns the model body, and by schema the tables it reads that dbt does not know yet.
    """
    from sqlglot import exp, parse_one
    from sqlglot.errors import SqlglotError

    try:
        statement = parse_one(sql, read=dialect)
    except SqlglotError as exc:
        raise ModelPromotionInvalid(unreadable_sql(exc)) from exc
    if not isinstance(statement, exp.Query):
        raise ModelPromotionInvalid("Only a read-only query can become a model.")
    models, sources = _models(project), _sources(project)
    built, known = _built(project)
    replacements: dict[str, str] = {}
    declared: dict[str, set[str]] = {}
    for index, table in enumerate(list(statement.find_all(exp.Table))):
        reference = table.args.get("catalog")
        if reference is not None and reference.name != catalog:
            raise ModelPromotionInvalid("The SQL reads a catalog outside this environment.")
        schema, name = table.db.lower(), table.name.lower()
        if not name or is_cte(table):
            continue
        if (schema, name) in built:
            jinja = built[(schema, name)]
        elif (schema, name) in sources:
            source, source_table = sources[(schema, name)]
            jinja = f"{{{{ source('{source}', '{source_table}') }}}}"
        elif name in models and not (schema and name in known):
            # Not in the manifest yet, or the SQL leaves out where it is. A model
            # that dbt builds in another schema is not this table.
            jinja = f"{{{{ ref('{name}') }}}}"
        elif _PLAIN.fullmatch(schema) and _PLAIN.fullmatch(name) and schema not in _OF_THE_ENGINE:
            declared.setdefault(schema, set()).add(table.name)
            jinja = f"{{{{ source('{_own_source(model, schema)}', '{table.name}') }}}}"
        else:
            # Not a table that a source can name: it stays as written, without the catalog.
            table.set("catalog", None)
            continue
        token = f"__phlo_ref_{index}__"
        replacements[token] = jinja
        alias = table.args.get("alias")
        replacement = exp.Table(this=exp.to_identifier(token))
        if alias is not None:
            replacement.set("alias", alias)
        table.replace(replacement)
    body = _TEMPLATE.sub(
        lambda found: f"{{{{ '{found[0]}' }}}}", statement.sql(dialect=dialect, pretty=True)
    )
    for token, jinja in replacements.items():
        body = body.replace(token, jinja)
    return body, declared


class DbtModelPromotion:
    """Make a query a model in ``models/queries`` of the project's dbt project."""

    label = "dbt"
    notes = (
        "Tables become ref() when dbt builds them and source() otherwise, so the model is "
        "built again when they change."
    )

    def prepare(self, project: Path) -> None:
        """Start an empty dbt project when the project has none."""
        from phlo_dbt.discovery import find_dbt_projects
        from phlo_dbt.scaffold import start_dbt_project

        if (project / DBT_ROOT / "dbt_project.yml").is_file():
            return
        if elsewhere := find_dbt_projects(project):
            raise ModelPromotionInvalid(
                f"This project's dbt project is in {elsewhere[0].relative_to(project)}. "
                f"phlo adds a new model only to one in {DBT_ROOT}."
            )
        start_dbt_project(project, get_project_name_from_config(project) or project.name)

    def plan(
        self,
        project: Path,
        *,
        origin: str,
        sql: str,
        model: str,
        catalog: str,
        dialect: str,
        about: str = "",
        columns: Mapping[str, str] | None = None,
    ) -> list[PromotedFile]:
        """Return the model and its description; raise when it cannot be promoted."""
        if not _MODEL.fullmatch(model):
            raise ModelPromotionInvalid("Model names use lowercase letters, digits and '_'.")
        if model in _models(project) and not (project / NEW_MODELS / f"{model}.sql").exists():
            raise ModelPromotionConflict(f"The project already has a dbt model called {model}.")
        body, declared = render_model(project, model, sql, catalog, dialect)
        content = f"-- Made from {origin}.\n{{{{ config(materialized='table') }}}}\n\n{body}\n"
        description = dump_yaml(
            {
                "version": 2,
                **(
                    {
                        "sources": [
                            {
                                "name": _own_source(model, schema),
                                "schema": schema,
                                "tables": [{"name": name} for name in sorted(names)],
                            }
                            for schema, names in sorted(declared.items())
                        ]
                    }
                    if declared
                    else {}
                ),
                "models": [
                    {
                        "name": model,
                        "description": about or f"Made from {origin} in Observatory.",
                        **(
                            {
                                "columns": [
                                    {"name": name, "description": text}
                                    for name, text in columns.items()
                                ]
                            }
                            if columns
                            else {}
                        ),
                    }
                ],
            }
        )
        return [
            PromotedFile(
                path=f"{NEW_MODELS}/{model}.{suffix}",
                content=text,
                exists=(project / NEW_MODELS / f"{model}.{suffix}").exists(),
            )
            for suffix, text in (("sql", content), ("yml", description))
        ]


__all__ = ["DbtModelPromotion", "NEW_MODELS", "render_model"]
