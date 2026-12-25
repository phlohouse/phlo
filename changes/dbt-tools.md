### Fixed
- phlo-dbt: `phlo dbt compile` installs the packages a project declares first
- phlo-dbt: `phlo dbt portability --compiled` no longer reports the database name that dbt itself writes
- phlo-dbt: accepted values and relationships written under `arguments:` are read
- phlo-dbt: making a query a model turns only the tables that dbt builds into `ref()`: a `with` name or a table of the same
  name in another schema is left alone, and versions, aliases, seeds and snapshots are found
- phlo-dbt: a description can be changed on one version of a versioned model
- phlo-dbt: `phlo dbt publishing scaffold` keeps the versions of a model apart
- phlo: the check of SQL for another engine keeps Jinja comments as they are, writes quotes inside text so that Trino reads
  them, and no longer stops on SQL it cannot read
- phlo: `phlo query` works, with a warning, when a dbt model or other asset of the project does not load
