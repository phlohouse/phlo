-- Single-use nonces for signed service tokens (phlo.security.service_identity).
-- The table lives on the connection's search path, where earlier releases
-- created it.
-- CREATE TABLE IF NOT EXISTS would create the table in the first schema of the
-- search path (the role's own schema once Phlo has created it) even when an
-- earlier release created it in public. Create it only when no table of that
-- name is visible on the path, so an existing table is kept, not shadowed.
DO $$
BEGIN
    IF to_regclass('phlo_service_token_nonces') IS NULL THEN
        CREATE TABLE phlo_service_token_nonces (
            nonce TEXT PRIMARY KEY,
            expires_at TIMESTAMPTZ NOT NULL
        );
    END IF;
END
$$;
