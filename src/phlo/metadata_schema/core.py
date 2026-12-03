"""Metadata schema components owned by the ``phlo`` package itself."""

from __future__ import annotations

from pathlib import Path

from phlo.metadata_schema.ledger import SchemaComponent, sql_step, tables_exist

# sql_step resolves "sql/" beside the given file; phlo's SQL lives at phlo/sql.
_SQL_ANCHOR = str(Path(__file__).resolve().parent.parent / "__init__.py")

RUN_EVIDENCE = SchemaComponent(
    name="phlo.run-evidence",
    existing=tables_exist("phlo.run_evidence_schema_version", "phlo.pipeline_run"),
    steps=(
        sql_step(_SQL_ANCHOR, 1, "002_create_run_evidence.sql", name="create_run_evidence"),
        sql_step(_SQL_ANCHOR, 2, "003_reconcile_run_evidence.sql", name="reconcile_run_evidence"),
        sql_step(
            _SQL_ANCHOR,
            3,
            "004_run_evidence_instrumentation.sql",
            name="run_evidence_instrumentation",
        ),
        sql_step(
            _SQL_ANCHOR,
            4,
            "005_run_evidence_resource_identity.sql",
            name="run_evidence_resource_identity",
        ),
        sql_step(_SQL_ANCHOR, 5, "006_run_evidence_run_list_index.sql", name="run_list_index"),
    ),
)

SCHEMA_REGISTRY = SchemaComponent(
    name="phlo.schema-registry",
    existing=tables_exist("phlo.schema_snapshots"),
    steps=(
        sql_step(_SQL_ANCHOR, 1, "001_create_schema_registry.sql", name="create_schema_registry"),
    ),
)

COMPLIANCE_AUDIT = SchemaComponent(
    name="phlo.compliance-audit",
    existing=tables_exist("compliance_audit_log"),
    steps=(sql_step(_SQL_ANCHOR, 1, "007_compliance_audit_log.sql", name="create_audit_log"),),
)

SERVICE_TOKEN_NONCES = SchemaComponent(
    name="phlo.service-token-nonces",
    existing=tables_exist("phlo_service_token_nonces"),
    steps=(sql_step(_SQL_ANCHOR, 1, "008_service_token_nonces.sql", name="create_nonce_table"),),
)

COMPONENTS = (RUN_EVIDENCE, SCHEMA_REGISTRY, COMPLIANCE_AUDIT, SERVICE_TOKEN_NONCES)
