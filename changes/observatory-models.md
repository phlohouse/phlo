### Added
- phlo-observatory: the Models page lists every model by team with its SQL, columns, checks and what depends on it. You can change one, try it on a private copy, ask for a review, put it live and undo it
- phlo-observatory: "Make it a table" turns a query, or a SQL cell of a notebook, into a model
- phlo: `phlo change list|show|live|undo`, `phlo try run --change`, and an optional `changes: {review: required, commit: true}` in `phlo.yaml` (ADR 0147)
- phlo-api: `/api/v1/changes`, and a model's file at `/api/v1/transform/models/{model}/source`
- phlo-mcp: tools to list, read, write and try a change to a model, and to ask for a review
- phlo-transform: a query can become a Phlo Transform model

### Changed
- phlo: `phlo try` shows the first rows of a table that is not live yet, and hides the rows of every try when `access_policies` hides something in another table
- phlo: `phlo backup` keeps the record of the changes that went live

### Removed
- phlo-transform: the editor it added to Observatory, with `.phlo/editors`. The Models page replaces it for every transformation provider
- phlo-api: `/api/v1/notebooks/promote` and `PHLO_NOTEBOOK_MODELS_DIR`. A query becomes a model through a change

### Fixed
- phlo: a failing `--json` command that another phlo command ran keeps its own error instead of one long string
- phlo-dbt: a model whose file was removed leaves the list of models
- phlo: when a table does not build, the reason comes before the checks that failed because of it, and `phlo try` no longer names those checks
- phlo-transform: a failed model says what went wrong as a sentence instead of a printed record
