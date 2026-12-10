### Added
- phlo-catalog-plugin: add the opt-in `catalog` service (phlo-catalog), pipeline hooks that record tables, models, columns, lineage and run, quality and contract signals, `phlo catalogue status | sync | export-yaml`, and the Observatory Catalogue extension
- phlo-api: proxy `/api/v1/catalog/*` to an enabled data catalogue service
- phlo-observatory: host installed UI extensions in the sidebar, command palette and `/extensions/<name>`, and group Settings into feature and extension tabs
- phlo-dbt: report the `schema.table` behind each dbt asset on transform and lineage events
