### Security
- phlo-api: Ask phlo leaves a failed run's error out of the log lines too while `show_errors` is off,
  and **Suggest models** never sends values from other people's queries.

### Fixed
- phlo-mcp: agents can cancel a run that still waits, and a trace that cannot be read is no longer
  reported as a run without one.
- phlo-mcp: `get_model_source` and `save_model_change` take a model's name as `list_models` shows it.
- phlo-mcp: the server finds the API on the project's `PHLO_API_PORT`.
- phlo-api: a refused request says which field is wrong and why.
- phlo-api: a run for a partition that the table does not have is refused, not started.
- phlo-dlt: checking a workflow no longer asks a load without partitions for `partition_date`.
- `phlo authz validate` also says when the query engine cannot enforce `access_policies`.
- `phlo env export` in a project without containers says so instead of failing with a traceback.
