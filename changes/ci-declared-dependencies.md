### Changed
- ci: an image scan that loses its connection to the registry is tried again, up to
  three times, instead of failing the whole run
- ci: every pull request checks that each package declares what it imports. The
  merge queue no longer repeats the package tests, which ran with every package
  installed and so could not notice; the nightly run still tests each package alone
- ci: `make check-quick` checks the example lock files when a requirement changes
- ci: the Go tests of the monitor screen run on every pull request that builds it

### Fixed
- images: the API, Dagster, Airflow and DBOS images no longer carry the package
  installer's download cache in a hidden layer, so they are smaller to download
- clickhouse: installing the package brings Pandera, which its schema conversion needs
- duckdb: installing the package brings fsspec, which reading files from object
  storage needs
- kafka: installing the package brings PyArrow, which writing batches needs
- dagster: the `postgres` extra installs what the pooled PostgreSQL storage needs
- dlt: the `pandera` extra installs what schema validation needs
- pandera: the `dlt` extra installs what reading a schema from data needs, and the
  command says so when dlt is missing
- testing: the `warehouses` extra installs what the warehouse emulators need
