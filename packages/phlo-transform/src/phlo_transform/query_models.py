"""Turn a query into a native Phlo Transform model."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from phlo.capabilities.model_promotion import (
    ModelPromotionConflict,
    ModelPromotionInvalid,
    PromotedFile,
)
from phlo.capabilities.read_only_query import unreadable_sql
from phlo.description_files import WordsFor
from phlo.descriptions import plan_words

from phlo_transform.settings import get_settings
from phlo_transform.workspace import find_workspace

NAMESPACE = "queries"
_MODEL = re.compile(r"^[a-z_][a-z0-9_]{0,63}$")


def _body(sql: str, catalog: str, dialect: str) -> str:
    """The query with its tables as ``schema.table``, the way the engine links models."""
    from sqlglot import exp, parse_one
    from sqlglot.errors import SqlglotError

    try:
        statement = parse_one(sql, read=dialect)
    except SqlglotError as exc:
        raise ModelPromotionInvalid(unreadable_sql(exc)) from exc
    if not isinstance(statement, exp.Query):
        raise ModelPromotionInvalid("Only a read-only query can become a model.")
    for table in statement.find_all(exp.Table):
        named = table.args.get("catalog")
        if named is not None and named.name != catalog:
            raise ModelPromotionInvalid("The SQL reads a catalog outside this environment.")
        table.set("catalog", None)
    return statement.sql(dialect=dialect, pretty=True)


class QueryModels:
    """Make a query a model in ``transforms/queries`` of the project's workspace."""

    label = "Phlo Transform"
    notes = "Tables stay as schema.table, which is how one model reads another."

    def prepare(self, project: Path) -> None:
        """Nothing to add: ``plan`` refuses a project without a workspace."""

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
        """Return the model's file and its words; raise when the query cannot become one."""
        if not _MODEL.fullmatch(model):
            raise ModelPromotionInvalid("Model names use lowercase letters, digits and '_'.")
        workspace = find_workspace(project, get_settings(project))
        if workspace is None:
            raise ModelPromotionInvalid("This project has no Phlo Transform workspace.")
        models = workspace / "transforms"
        if any(file.stem == model for file in models.rglob("*.sql")):
            raise ModelPromotionConflict(f"There is a model called {model} already.")
        target = models / NAMESPACE / f"{model}.sql"
        words = plan_words(
            project.resolve(),
            WordsFor(
                table=f"{NAMESPACE}.{model}",
                asset=model,
                description=about or f"Made from {origin}.",
                columns=columns or {},
            ),
        )
        return [
            PromotedFile(
                path=target.relative_to(project.resolve()).as_posix(),
                content=f"-- Made from {origin}.\n\n{_body(sql, catalog, dialect)}\n",
                exists=target.exists(),
            ),
            *(PromotedFile(path=file.path, content=file.content, exists=False) for file in words),
        ]


__all__ = ["NAMESPACE", "QueryModels"]
