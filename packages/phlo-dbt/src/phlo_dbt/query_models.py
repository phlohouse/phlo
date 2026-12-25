"""Turn a query into a dbt model of the project.

The model belongs in ``workflows/transforms/dbt/models/queries/<name>.sql`` with
a small ``.yml`` describing where it came from. Tables the SQL reads become
``ref()`` when dbt builds them, ``source()`` when a dbt source declares them,
and plain ``schema.table`` otherwise, so the
model keeps its lineage wherever dbt can see it. Nothing is overwritten: an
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
from phlo.sql_changes import is_cte
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

DBT_ROOT = "workflows/transforms/dbt"
NEW_MODELS = f"{DBT_ROOT}/models/queries"
# What dbt would read as a template, in a query that somebody wrote as SQL.
_TEMPLATE = re.compile(r"\{[{%#]")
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
    """(schema, table) -> (source name, table name) from dbt source declarations."""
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
            for table in source.get("tables") or []:
                if isinstance(table, dict) and isinstance(table.get("name"), str):
                    identifier = str(table.get("identifier") or table["name"]).lower()
                    found[(schema, identifier)] = (source["name"], table["name"])
    return found


def render_model(project: Path, sql: str, catalog: str, dialect: str) -> str:
    """Rewrite table references for dbt and return the model body."""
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
        else:
            # Not dbt's: it stays as written, without the catalog.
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
    return body


class DbtModelPromotion:
    """Make a query a model in ``models/queries`` of the project's dbt project."""

    label = "dbt"
    notes = (
        "Tables become ref() when dbt builds them, source() when a source declares "
        "them, and stay as schema.table otherwise."
    )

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
        if not (project / DBT_ROOT / "dbt_project.yml").is_file():
            raise ModelPromotionInvalid(f"This project has no dbt project at {DBT_ROOT}.")
        if model in _models(project) and not (project / NEW_MODELS / f"{model}.sql").exists():
            raise ModelPromotionConflict(f"The project already has a dbt model called {model}.")
        body = render_model(project, sql, catalog, dialect)
        content = f"-- Made from {origin}.\n{{{{ config(materialized='table') }}}}\n\n{body}\n"
        description = dump_yaml(
            {
                "version": 2,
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
