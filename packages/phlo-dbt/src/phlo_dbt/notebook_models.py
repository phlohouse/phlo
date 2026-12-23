"""Turn a notebook's lakehouse SQL cell into a dbt model in the project.

The model lands in ``workflows/transforms/dbt/models/notebooks/<name>.sql`` with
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
from pathlib import Path
from typing import Any

import yaml
from phlo.capabilities.model_promotion import (
    ModelPromotionConflict,
    ModelPromotionInvalid,
    PromotedFile,
)
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

DBT_ROOT = "workflows/transforms/dbt"
PROMOTED_DIR = f"{DBT_ROOT}/models/notebooks"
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


def render_model(project: Path, sql: str, catalog: str, dialect: str) -> str:
    """Rewrite table references for dbt and return the model body."""
    from sqlglot import exp, parse_one
    from sqlglot.errors import ParseError

    try:
        statement = parse_one(sql, read=dialect)
    except ParseError as exc:
        raise ModelPromotionInvalid("The cell's SQL could not be parsed.") from exc
    if not isinstance(statement, exp.Query):
        raise ModelPromotionInvalid("Only a read-only query can become a model.")
    models, sources = _models(project), _sources(project)
    replacements: dict[str, str] = {}
    for index, table in enumerate(list(statement.find_all(exp.Table))):
        reference = table.args.get("catalog")
        if reference is not None and reference.name != catalog:
            raise ModelPromotionInvalid("The SQL reads a catalog outside this environment.")
        schema, name = table.db.lower(), table.name.lower()
        if not name:
            continue
        if name in models:
            jinja = f"{{{{ ref('{name}') }}}}"
        elif (schema, name) in sources:
            source, source_table = sources[(schema, name)]
            jinja = f"{{{{ source('{source}', '{source_table}') }}}}"
        elif schema:
            jinja = f"{schema}.{name}"
        else:
            continue
        token = f"__phlo_ref_{index}__"
        replacements[token] = jinja
        alias = table.args.get("alias")
        replacement = exp.Table(this=exp.to_identifier(token))
        if alias is not None:
            replacement.set("alias", alias)
        table.replace(replacement)
    body = statement.sql(dialect=dialect, pretty=True)
    for token, jinja in replacements.items():
        body = body.replace(token, jinja)
    return body


class DbtModelPromotion:
    """Promote notebook SQL into ``models/notebooks`` of the project's dbt project."""

    directory = PROMOTED_DIR
    label = "dbt"
    notes = (
        "Tables become ref() when the project has a dbt model of that name, source() "
        "when a source declares them, and stay as schema.table otherwise."
    )

    def plan(
        self,
        project: Path,
        *,
        notebook: str,
        cell_name: str | None,
        sql: str,
        model: str,
        catalog: str,
        dialect: str,
    ) -> list[PromotedFile]:
        """Return the model and its description; raise when it cannot be promoted."""
        if not _MODEL.fullmatch(model):
            raise ModelPromotionInvalid("Model names use lowercase letters, digits and '_'.")
        if not (project / DBT_ROOT / "dbt_project.yml").is_file():
            raise ModelPromotionInvalid(f"This project has no dbt project at {DBT_ROOT}.")
        if model in _models(project) and not (project / PROMOTED_DIR / f"{model}.sql").exists():
            raise ModelPromotionConflict(f"The project already has a dbt model called {model}.")
        origin = f"notebooks/{notebook}" + (f", cell {cell_name}" if cell_name else "")
        body = render_model(project, sql, catalog, dialect)
        content = f"-- Promoted from {origin}.\n{{{{ config(materialized='table') }}}}\n\n{body}\n"
        description = dump_yaml(
            {
                "version": 2,
                "models": [
                    {
                        "name": model,
                        "description": f"Promoted from {origin} in Observatory.",
                        "meta": {"phlo": {"notebook": notebook, "cell": cell_name}},
                    }
                ],
            }
        )
        return [
            PromotedFile(
                path=f"{PROMOTED_DIR}/{model}.{suffix}",
                content=text,
                exists=(project / PROMOTED_DIR / f"{model}.{suffix}").exists(),
            )
            for suffix, text in (("sql", content), ("yml", description))
        ]


__all__ = ["DbtModelPromotion", "PROMOTED_DIR", "render_model"]
