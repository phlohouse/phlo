### Changed

- Dagster's event log no longer opens a second database connection for every materialization to check that its asset event tags table exists. The pooled event log storage remembers a table once it has found it, and forgets them all when the schema is upgraded. Storing the events of a 50-model dbt group went from 2.1 s to 1.35 s.
