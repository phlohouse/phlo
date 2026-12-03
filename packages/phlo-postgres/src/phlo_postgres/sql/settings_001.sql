-- Observatory settings (phlo_postgres.settings_store). The table lives on the
-- connection's search path.
-- CREATE TABLE IF NOT EXISTS would create the table in the first schema of the
-- search path (the role's own schema once Phlo has created it) even when an
-- earlier release created it in public. Create it only when no table of that
-- name is visible on the path, so an existing table is kept, not shadowed.
DO $$
BEGIN
    IF to_regclass('phlo_settings') IS NULL THEN
        CREATE TABLE phlo_settings (
            scope TEXT NOT NULL,
            namespace TEXT NOT NULL,
            settings JSONB NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (scope, namespace)
        );
    END IF;
END
$$;
