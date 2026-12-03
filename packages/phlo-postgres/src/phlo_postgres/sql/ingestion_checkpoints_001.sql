-- Ingestion checkpoints (phlo_postgres.checkpoints).
CREATE SCHEMA IF NOT EXISTS phlo;

CREATE TABLE IF NOT EXISTS phlo.ingestion_checkpoints (
    checkpoint_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id TEXT NOT NULL,
    target_table TEXT NOT NULL,
    status TEXT NOT NULL,
    ranges JSONB NOT NULL DEFAULT '[]'::jsonb,
    snapshot_id BIGINT,
    release_id TEXT,
    idempotency_key TEXT,
    failure_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS ingestion_checkpoints_idempotency_key_idx
ON phlo.ingestion_checkpoints (idempotency_key)
WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS ingestion_checkpoints_source_status_idx
ON phlo.ingestion_checkpoints (source_id, status);
