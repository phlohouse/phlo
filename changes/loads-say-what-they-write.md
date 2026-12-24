### Added

- phlo: an asset can name the tables it reads (`AssetSpec.reads`), and depends on every asset that declares it writes them. It works for any package that loads tables (ADR 0151).
- phlo-dbt: a model runs after the load that writes its source table. `phlo_asset_key` is only needed for a table that no Phlo asset declares.
- phlo-transform: a model runs after the load that writes the table it reads. `[phlo_transform.sources]` is only needed for a table that no Phlo asset declares.

### Changed

- phlo-dbt: a source called `dagster_assets` or `raw_...` is no longer assumed to be written by a dlt load. The load that declares the table is used.

### Fixed

- phlo-catalog-plugin: lineage names the tables a model read when one load writes several, and for Phlo Transform models too.
- phlo-sling: a replication declares the table it writes, so checks on that table run with it.
