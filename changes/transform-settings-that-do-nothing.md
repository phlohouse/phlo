### Fixed
- phlo-transform: refuse a misspelt `[phlo_transform.…]` section and a table name
  without quotes, name the commands that exist in its errors, and let
  `phlo transform check` find two models with the same file name
- phlo-transform: say which setting is wrong, such as `PHLO_TRANSFORM_JOBS=many`.
  `phlo materialize` said that the project has no such asset
- phlo-transform: make `phlo transform translate --json` return JSON
- phlo-transform: refuse `phlo transform use dbt` when `phlo.yaml` or the shell
  names another engine. It said that dbt was active, and nothing changed
