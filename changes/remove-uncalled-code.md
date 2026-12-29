
### Removed
- phlo-api: the old pipeline wizard, search, actions and overview of Observatory, which no page and no address has used since they were replaced
- phlo-api: the setting `PHLO_WORKFLOW_WIZARD_SECRET`, which only the old pipeline wizard read
- The `get_run_status` and `get_materialization_history` methods of orchestrator operations providers, which nothing called
- phlo: the settings `PHLO_NO_AUTO_DISCOVER` and `PLUGINS_AUTO_DISCOVER`, which did nothing: phlo loads plugins when something asks for them
- phlo-dbt: `phlo_dbt.dbt_inject` and `phlo_dbt.dbt_schema`, phlo-dlt: `validate_with_pandera`, and phlo-trino: `trino_type_to_pandas`, which nothing in phlo used
