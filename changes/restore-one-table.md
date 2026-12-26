### Added

- `phlo restore <backup> --table raw.orders` brings back one table from a backup while everything keeps running, in its place or under another name with `--as`. `phlo backup tables <backup>` lists the tables a backup has. Observatory's Backups page can do it too.
- `phlo migrate tables` also moves tables to and from Delta and ClickHouse.

### Fixed

- Missing values stay missing when phlo loads or delivers them into a ClickHouse column of the type `LowCardinality(Nullable(String))`. They became empty texts.
- A project without containers that keeps its catalogue in PostgreSQL starts again after a restore on another computer. PostgreSQL refused its restored folder because others could open it.
