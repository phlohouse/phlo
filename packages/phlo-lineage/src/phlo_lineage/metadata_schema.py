"""The lineage tables in the metadata database, as versioned schema steps."""

from __future__ import annotations

from phlo.metadata_schema.ledger import SchemaComponent, sql_step, tables_exist

LINEAGE = SchemaComponent(
    name="phlo-lineage",
    existing=tables_exist("phlo.asset_lineage_nodes", "phlo.row_lineage"),
    steps=(
        sql_step(__file__, 1, "001_create_schema.sql", name="create_lineage"),
        sql_step(__file__, 2, "002_create_column_lineage.sql", name="column_lineage"),
    ),
)

COMPONENTS = (LINEAGE,)
