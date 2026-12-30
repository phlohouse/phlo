### Changed
- phlo: convert 35 workspace package `__init__.py` roots to PEP 562 lazy `__getattr__` exports matching `phlo_dagster` so importing a submodule does not eagerly load heavy provider dependencies
- phlo: lazily import provider resource/migrator classes in `phlo_delta`, `phlo_iceberg`, `phlo_duckdb`, and `phlo_ducklake` plugins
- phlo: replace generic `copy.deepcopy` in `phlo.plugins._service_yaml` with a YAML-safe recursive clone and avoid double project-env reads in `phlo.orchestrators.selection`
