"""ADR 0072 metadata schema registration for phlo-catalog."""

from __future__ import annotations

from phlo.metadata_schema.ledger import SchemaComponent, sql_step, tables_exist

CATALOG = SchemaComponent(
    name="phlo-catalog",
    existing=tables_exist("catalog.assets"),
    steps=(
        sql_step(__file__, 1, "001_initial_catalog.sql", name="initial_catalog"),
        sql_step(__file__, 2, "002_column_human_tags.sql", name="column_human_tags"),
    ),
)

COMPONENTS = (CATALOG,)
