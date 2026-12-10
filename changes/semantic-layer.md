### Added
- phlo: an opt-in semantic layer. Semantic models and metrics (simple, ratio, derived) are defined once in `semantic/*.yml`, in dbt's shape, and compiled to the selected query engine's SQL dialect. They are served by `/api/v1/semantic` (catalogue, compile, query), by `SELECT … FROM semantic.metrics` in the Query page and notebook SQL cells, and by `phlo semantic validate|list|compile|query|publish`. Queries run through the engine's read-only path, so access policies and masking apply.
- phlo: `semantic_sink` capability for BI tools that take semantic models as datasets.
- phlo-superset: publishes each semantic model as a dataset with its metrics (`phlo semantic publish`, and on `phlo services start`).
- phlo-observatory: the Metrics page shows the semantic layer and runs its metrics by dimension and time grain.

### Removed
- phlo: the unused `phlo.plugins.SemanticLayerProvider` and `phlo.plugins.SemanticModel` sketch, replaced by `phlo.semantic` and the `semantic_sink` capability.

### Fixed
- phlo-clickhouse: read-only queries use standard outer-join semantics (`join_use_nulls`), so an unmatched joined column is NULL rather than the type's default, as on other engines.
