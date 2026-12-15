### Fixed

- phlo, phlo-dbt: `phlo dbt`, the dbt deps/compile hook, `phlo exports`, `phlo semantic query`, `phlo retention` and `phlo services exec` now run commands in the Dagster services as the host user those services run as, not root. Root-owned files they left in dbt `target/`, `/tmp/phlo`, `data/` and `.phlo/` made the next `phlo materialize` fail with permission errors (#1542). `phlo services exec --user root` still runs as root when needed. The dbt hook also uses the project's container backend instead of always calling `docker`.
