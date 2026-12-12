### Changed

- `phlo materialize` turns Python's cyclic garbage collector off while the run process loads Dagster and the project's definitions, then freezes what it loaded and turns the collector back on before the run executes. Loading allocates millions of long-lived objects, and the collector walked them about 700 times for nothing. In a medium lakehouse (25 dlt assets, 50 dbt models) a one-asset materialize went from 9.9 s to 8.7 s and the 50-model dbt group from 20.5 s to 17.0 s.
