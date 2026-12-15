### Fixed

- `phlo services add`, `phlo services remove`, `phlo services init` (`--secure`, `--tls`, `--query-auth`, `--profile`), `phlo services upgrade` and `phlo config upgrade` no longer drop the comments in `phlo.yaml`. They rewrote the whole file from its parsed values, so every comment `phlo init` wrote, and every note the user added, was lost on the first change. Only the lines of keys whose values change are rewritten now, nested keys included; the result is checked to load as the intended settings.
- `phlo dbt publishing scaffold` keeps the comments of an existing publishing file the same way.
