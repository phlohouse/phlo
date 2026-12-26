### Removed
- phlo: remove `quality_threshold`, `max_failures` and `notify` from `SLA`. Nothing used them. Use
  `warn_threshold` on a check, and `phlo alerts on` to be told.
- phlo: remove the `PHLO_AUTHENTICATION_METHOD` name of `PHLO_AUTHENTICATION_PROVIDER`.
- phlo: remove eight error codes, and the exceptions behind them, that no failure ever showed.

### Added
- phlo: `phlo compliance export-evidence --without-signatures`, for a project where nobody signs
  approvals.

### Changed
- phlo: `phlo compliance export-evidence` puts the project's audit log, its signed approvals and a
  description of the system in the file. Without extra options the file was empty.
- phlo: `PHLO_AUTH_STATIC_ENABLED`, `PHLO_AUTH_PROXY_ENABLED`, `PHLO_AUTH_SERVICE_ENABLED`,
  `PHLO_AUTH_JWT_ENABLED` and `PHLO_DEV_MODE` take true or false, and another word is refused.

### Fixed
- phlo: a dataset can be promoted and published. Phlo never read the results of a table's checks, so
  it always said that the table had none. `pii=True` on a contract now also says how sensitive the
  data is.
- phlo: `@phlo.publish(approve=True)` holds the runs that write the table until a person approves
  them. It did nothing.
- phlo: the audit log has every command that changes the project or its services, with who ran it
  and whether it worked. It was empty unless Observatory or an assistant made the change.
- phlo: `phlo audit query` and `phlo audit tail` say when there is nothing, and read older files
  too.
- phlo: the package that `phlo plugin create` writes includes its `service.yaml` when it is built.
- phlo-mcp: `search_contracts` gives the matches after the first page, too. They were left out without
  a word.
- phlo-dlt: a load with `add_metadata_columns=False` and a `validation_schema` works. It failed,
  because the table asked for phlo's own columns.
- phlo-dlt: a load no longer says that a new column will not be written when it is.
- phlo-transform: a model that the engine refuses to build gives the reason, such as that it needs
  `--full-refresh`. It said `the engine reported status 'missing'`.
- phlo: `enabled` and `authorization` of a service under `infrastructure.services` count.
- phlo-api: the container reads the workflows folder that `PHLO_WORKFLOWS_PATH` names in the shell.
- phlo-catalog-plugin: `phlo catalog` commands use `PHLO_CATALOG_PORT` when no address is set.
