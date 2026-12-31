"""The API's tables in the metadata database, as versioned schema steps."""

from __future__ import annotations

from phlo.metadata_schema.ledger import SchemaComponent, sql_step, tables_exist

from phlo_api.migrations import configurable_environments_ready

API = SchemaComponent(
    name="phlo-api",
    existing=tables_exist("phlo.query_execution", "phlo.incident", "phlo.query_usage_event"),
    steps=(
        sql_step(__file__, 1, "001_incidents.sql", name="incidents"),
        sql_step(__file__, 2, "002_query_usage.sql", name="query_usage"),
        sql_step(__file__, 3, "003_incident_query_parity.sql", name="incident_query_parity"),
        sql_step(__file__, 4, "004_notification_read_state.sql", name="notification_read_state"),
        # Rewrites constraints on tables writers use, so it never runs at startup.
        sql_step(
            __file__,
            5,
            "004_configurable_environments.sql",
            name="configurable_environments",
            offline=True,
            ready=configurable_environments_ready,
        ),
        sql_step(__file__, 6, "005_query_as_typed.sql", name="query_as_typed"),
        sql_step(__file__, 7, "006_people.sql", name="people"),
        sql_step(__file__, 8, "007_failed_load_read.sql", name="failed_load_read"),
        sql_step(__file__, 9, "008_incident_restart.sql", name="incident_restart"),
        sql_step(__file__, 10, "009_problems.sql", name="problems"),
        sql_step(__file__, 11, "010_problems_by_itself.sql", name="problems_by_itself"),
    ),
)

COMPONENTS = (API,)
