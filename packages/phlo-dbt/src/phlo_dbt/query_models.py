"""Turn a query into a dbt model of the project.

The model belongs in ``workflows/transforms/dbt/models/queries/<name>.sql`` with
a small ``.yml`` describing where it came from. Tables the SQL reads become
``ref()`` when the project already has a dbt model of that name, ``source()``
when a dbt source declares them, and plain ``schema.table`` otherwise, so the
model keeps its lineage wherever dbt can see it. Nothing is overwritten: an
existing model of the same name is a conflict.

This module imports only sqlglot and PyYAML, never dbt itself, so the Phlo API
can plan a promotion without loading dbt.
"""

from __future__ import annotations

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


def _is_part(table: Any) -> bool:
    """Whether ``table`` is a WITH of the query, and no table of the lakehouse."""
    if table.db:
        return False
    node, inside = table.parent, None
    while node is not None:
        around = node.args.get("with_")
        for cte in around.expressions if around else ():
            if cte is inside and not around.args.get("recursive"):
                # It reads a table of its own name, and those after it are not there yet.
                break
            if cte.alias.lower() == table.name.lower():
                return True
        if node.key == "cte":
            inside = node
        node = node.parent
    return False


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
    parts = {id(table) for table in statement.find_all(exp.Table) if _is_part(table)}
    replacements: dict[str, str] = {}
    for index, table in enumerate(list(statement.find_all(exp.Table))):
        reference = table.args.get("catalog")
        if reference is not None and reference.name != catalog:
            raise ModelPromotionInvalid("The SQL reads a catalog outside this environment.")
        schema, name = table.db.lower(), table.name.lower()
        if not name or id(table) in parts:
            continue
        # A source names the schema too, so it is the closer match of the two.
        if (schema, name) in sources:
            source, source_table = sources[(schema, name)]
            jinja = f"{{{{ source('{source}', '{source_table}') }}}}"
        elif name in models:
            jinja = f"{{{{ ref('{name}') }}}}"
        else:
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
        "Tables become ref() when the project has a dbt model of that name, source() "
        "when a source declares them, and stay as schema.table otherwise."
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
