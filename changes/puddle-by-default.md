### Changed
- phlo: `phlo init` makes a puddle, which needs no Docker, unless you name another stack. For a lake,
  which was the default, add `--stack lake`. `--object-store` and `--wap` need it too, and say so.
  Projects you already have do not change
- phlo: a new project names its stack in `pyproject.toml`, such as `phlo[lake,dagster]`.
  `phlo[defaults]` still installs a lake on Dagster
- phlo-dbt: the templates `basic` and `dbt-medallion` use dbt on every stack

### Fixed
- phlo-dbt: the next step that `dbt-medallion` prints builds all its models, instead of failing on a
  table that does not exist yet
