-- Shared API operation controls: idempotency, exclusions, rate buckets and the
-- durable operation journal. Tables live on the connection's search path.
-- CREATE TABLE IF NOT EXISTS would create the table in the first schema of the
-- search path (the role's own schema once Phlo has created it) even when an
-- earlier release created it in public. Create it only when no table of that
-- name is visible on the path, so an existing table is kept, not shadowed.
DO $$
BEGIN
    IF to_regclass('phlo_api_operations') IS NULL THEN
        CREATE TABLE phlo_api_operations (
            namespace TEXT NOT NULL, key_hash TEXT NOT NULL, operation TEXT NOT NULL,
            target TEXT NOT NULL, exclusion_target TEXT NOT NULL,
            state TEXT NOT NULL, response_json TEXT NOT NULL DEFAULT '',
            expires_at TIMESTAMPTZ NOT NULL DEFAULT (now() + interval '24 hours'),
            PRIMARY KEY (namespace, key_hash, operation, target)
        );
    END IF;
END
$$;
CREATE UNIQUE INDEX IF NOT EXISTS phlo_api_operations_active_target
    ON phlo_api_operations(namespace, operation, exclusion_target)
    WHERE state IN ('pending', 'unknown');
DO $$
BEGIN
    IF to_regclass('phlo_api_operation_resolutions') IS NULL THEN
        CREATE TABLE phlo_api_operation_resolutions (
            id BIGSERIAL PRIMARY KEY, namespace TEXT NOT NULL, key_hash TEXT NOT NULL,
            operation TEXT NOT NULL, target TEXT NOT NULL, resolution TEXT NOT NULL,
            resolved_by TEXT NOT NULL, evidence_json TEXT NOT NULL,
            resolved_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
    END IF;
END
$$;
DO $$
BEGIN
    IF to_regclass('phlo_api_rate_buckets') IS NULL THEN
        CREATE TABLE phlo_api_rate_buckets (
            namespace TEXT NOT NULL, subject_hash TEXT NOT NULL, operation TEXT NOT NULL,
            events DOUBLE PRECISION[] NOT NULL,
            PRIMARY KEY(namespace, subject_hash, operation)
        );
    END IF;
END
$$;
DO $$
BEGIN
    IF to_regclass('phlo_api_operation_journal') IS NULL THEN
        CREATE TABLE phlo_api_operation_journal (
            namespace TEXT NOT NULL, operation_id TEXT NOT NULL,
            action TEXT NOT NULL, target TEXT NOT NULL, state TEXT NOT NULL,
            entry_json TEXT NOT NULL,
            PRIMARY KEY(namespace, operation_id)
        );
    END IF;
END
$$;
CREATE UNIQUE INDEX IF NOT EXISTS phlo_api_journal_active_target
    ON phlo_api_operation_journal(namespace, action, target)
    WHERE state IN ('claimed', 'submitted', 'unknown');
