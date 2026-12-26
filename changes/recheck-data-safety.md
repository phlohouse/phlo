### Fixed
- phlo-delta: a batch that lacks a column, because no row had a value for it, sets that column to null. An append or an overwrite with such a batch failed, and a merge kept the old values without a word.
- phlo-delta: merges, deletes and retention run again when another writer got ahead of them, instead of failing the load
- phlo-delta: rolling a table back to the version it is already at does nothing, instead of failing
- phlo-airflow: a day that a schedule missed is loaded together with the tables that read it, also when those were built without that day
- phlo-airflow: under write-audit-publish, changing or removing a schedule, a watch or an asset while its run was going held up later runs of its tables for up to 18 hours, or for good. That run now counts as failed.
- phlo-dagster: `phlo try` says why a model was refused or failed as a whole. It gave only the name of the step.
- phlo, phlo-duckdb, phlo-api: exports and query results write small decimals with all their digits. The zero of a decimal column arrived as `0E-9`.
