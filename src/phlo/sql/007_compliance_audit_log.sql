-- Append-only sealed audit log (phlo.compliance.audit.store). The table lives
-- on the connection's search path, where earlier releases created it.
-- CREATE TABLE IF NOT EXISTS would create the table in the first schema of the
-- search path (the role's own schema once Phlo has created it) even when an
-- earlier release created it in public. Create it only when no table of that
-- name is visible on the path, so an existing table is kept, not shadowed.
DO $$
BEGIN
    IF to_regclass('compliance_audit_log') IS NULL THEN
        CREATE TABLE compliance_audit_log (
            id SERIAL PRIMARY KEY,
            surface VARCHAR(255) NOT NULL,
            sequence_number BIGINT NOT NULL,
            sealed_at TIMESTAMPTZ NOT NULL,
            previous_hash VARCHAR(64) NOT NULL,
            record_hash VARCHAR(64) NOT NULL,
            event_data JSONB NOT NULL,
            UNIQUE(surface, sequence_number)
        );
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS idx_compliance_audit_log_surface_seq
    ON compliance_audit_log(surface, sequence_number);
