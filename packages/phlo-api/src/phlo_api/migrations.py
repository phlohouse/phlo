"""Compatibility entry point for the API's schema migrations.

The API's tables are now one component of Phlo's metadata schema
(:mod:`phlo_api.metadata_schema`). ``python -m phlo_api.migrations`` takes the
same flags as, and runs, ``python -m phlo.metadata_schema``. The readiness
check of the configurable-environments step stays here for its callers.
"""

from typing import Any

from phlo.metadata_schema.__main__ import main

_TABLES = (
    "incident",
    "incident_event",
    "incident_signal",
    "incident_command",
    "incident_subscription",
    "incident_follow_up",
    "incident_schema_decision",
    "asset_incident_policy",
    "asset_query_usage",
    "query_execution",
    "incident_effect",
)
_PATTERN = "^[a-z][a-z0-9_-]{0,62}$"


def configurable_environments_ready(cursor_or_connection: Any) -> bool:
    """Check every provider-owned constraint, not only table presence or liveness."""
    if hasattr(cursor_or_connection, "execute"):
        return _environments_ready(cursor_or_connection)
    with cursor_or_connection.cursor() as cursor:
        return _environments_ready(cursor)


def _environments_ready(cursor: Any) -> bool:
    cursor.execute(
        "SELECT r.relname, pg_get_constraintdef(c.oid), c.convalidated "
        "FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid "
        "JOIN pg_namespace n ON n.oid = r.relnamespace "
        "WHERE n.nspname = 'phlo' AND c.contype = 'c' "
        "AND c.conname = r.relname || '_env_check' AND r.relname = ANY(%s)",
        (list(_TABLES),),
    )
    checks = {name: (definition, validated) for name, definition, validated in cursor.fetchall()}
    return set(checks) == set(_TABLES) and all(
        validated and _PATTERN in definition and " ~ " in definition
        for definition, validated in checks.values()
    )


__all__ = ["configurable_environments_ready", "main"]

if __name__ == "__main__":
    main()
