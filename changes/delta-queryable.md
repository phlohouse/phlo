### Added
- phlo-delta: tables written to Delta Lake are queryable through the project's query engine straight away. The table store announces each table it creates and the engine registers it; with Trino the table appears as `delta.<schema>.<table>` with no `register_table` call by hand.
- Query engines can implement the optional `FileTableRegistrar` capability to make tables of catalog-less formats queryable. Trino implements it for Delta Lake.
- phlo-delta is a supported optional package: a nightly live run ingests into Delta Lake in a fresh project and queries the result.
