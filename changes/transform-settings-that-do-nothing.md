### Fixed
- phlo-transform: refuse a misspelt `[phlo_transform.…]` section and a table name
  without quotes, name the commands that exist in its errors, and let
  `phlo transform check` find two models with the same file name
- phlo-transform: say which setting is wrong, such as `PHLO_TRANSFORM_JOBS=many`.
  `phlo materialize` said that the project has no such asset
- phlo-transform: make `phlo transform translate --json` return JSON
