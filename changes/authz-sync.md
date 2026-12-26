### Changed
- phlo: a role such as `analyst` becomes the Postgres role `phlo_analyst`, which `phlo authz sync` creates without a sign-in

### Fixed
- phlo: `phlo authz sync` works for a rule on a schema, such as `sales.*`; one refused grant no longer stops the ones after it
- phlo: `phlo authz plan`, `sync` and `verify` cover the services that the project runs, not every installed package
- phlo-trino: Iceberg and Delta tables take no grants, which `phlo authz sync` now says instead of failing
- phlo: `phlo authz plan`, `sync` and `verify` with `--path` use the services of that project, not of the current folder
- phlo-minio: `phlo authz sync` creates the group of a role, and its rules name the folder where the tables are
- phlo-minio: a rule for one table no longer opens tables whose name starts the same
- phlo-nessie: `phlo authz sync` says when Nessie does not follow its rules yet, and when it needs a restart
