### Added

- Observatory: find a table among hundreds by its name, description or columns, by team, or by how it is doing. A misspelled name gets a suggestion.
- Observatory: keep your own lists of tables.
- Observatory: a Map that starts from one table and shows what it is built from, what uses it, and who notices first when it fails.
- Observatory: find a row in a table, and see its rows as a chart.
- Observatory: a value that an access policy hides says "Hidden", so that it does not look empty.
- phlo-api: `/api/v1/tables`, `/api/v1/tables/about`, `/api/v1/tables/map` and `/api/v1/table-lists`. `/api/v1/assets/{id}/preview` takes `find`.
- phlo: an access policy surface says whether Observatory reads through it (`in_observatory`).

### Changed

- Observatory: a table's page starts with whether the table is up to date, whether it is right and who looks after it. Its tabs are Overview, Data, Columns, Where it comes from, History, Checks and Who can see it.
- Observatory: a failed load is in the table's history, between the versions it kept. Each version has a button to go back to it.
- phlo-dbt: a model without a description has none, instead of "dbt model" and its name.

### Fixed

- phlo-api: a table's earlier versions can be read in a new lakehouse. The API asked Nessie on the port of the host machine and got no answer.
- phlo-api: filters on a table's rows work on stores other than Iceberg.
- Observatory: data products, incidents and the search box find every table, not only the first few hundred.
- Observatory: a query opened from a table is no longer named after another table.
