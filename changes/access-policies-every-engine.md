### Added
- phlo-duckdb: enforce `access_policies` column masks and row filters on notebook SQL, asset previews and table previews, including through lake views

### Changed
- phlo: `access_policies` require the selected query engine to declare `access_policy_enforcer`; only that engine checks the masks' dialect
- phlo-api: the Observatory table-preview endpoint refuses a protected table unless the engine's preview applies the policies

### Security
- phlo-duckdb: the read-only path refuses two-part names that reach another attached database, such as the DuckLake catalogue
