### Fixed
- phlo-nessie, phlo-iceberg: a branch with a slash in its name (`feature/new-model`)
  works everywhere, not only in `phlo branch`
- phlo-nessie: a refused or failed answer from Nessie is an error, and no longer
  reads as a branch that does not exist
- phlo-nessie: the catalogue scanner finds the tables through Nessie itself, so
  OpenMetadata sync works without a query engine
- phlo-polaris: `phlo polaris migrate-from-nessie --confirm` is accepted as
  documented and registers the tables; it and `phlo polaris bootstrap` exit with an
  error when something fails
