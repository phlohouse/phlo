"""phlo-postgres's tables in the metadata database, as versioned schema steps."""

from __future__ import annotations

from phlo.metadata_schema.ledger import SchemaComponent, sql_step, tables_exist

OPERATION_CONTROLS = SchemaComponent(
    name="phlo-postgres.operation-controls",
    existing=tables_exist("phlo_api_operations"),
    steps=(sql_step(__file__, 1, "operation_controls_001.sql", name="create_controls"),),
)

SETTINGS = SchemaComponent(
    name="phlo-postgres.settings",
    existing=tables_exist("phlo_settings"),
    steps=(sql_step(__file__, 1, "settings_001.sql", name="create_settings"),),
)

INGESTION_CHECKPOINTS = SchemaComponent(
    name="phlo-postgres.ingestion-checkpoints",
    existing=tables_exist("phlo.ingestion_checkpoints"),
    steps=(sql_step(__file__, 1, "ingestion_checkpoints_001.sql", name="create_checkpoints"),),
)

COMPONENTS = (OPERATION_CONTROLS, SETTINGS, INGESTION_CHECKPOINTS)
