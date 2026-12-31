### Changed
- phlo: a new puddle or pond no longer installs dbt, because it does not use it. You still get dbt when you create the project with
  `--transform dbt` or from a dbt template. If you have a puddle or
  pond that already uses dbt, add the `dbt` extra, as in `phlo[puddle,dbos,dbt]`, before you run `uv sync`
