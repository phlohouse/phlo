### Removed
- phlo: remove `phlo authz revert`, which worked for one service of four and needed ids that no
  command showed. Change the rules back and run `phlo authz sync` instead.
- phlo: remove `--environment` from `phlo authz plan`, `sync` and `verify`. It did nothing.

### Changed
- phlo-nessie: `phlo branch list` lists branches only. `--all` adds the tags, which were always
  listed, as branches.

### Fixed
- phlo: `phlo authz plan` shows the services that it could not ask, and exits with 1 for them.
- phlo: `phlo authz plan`, `sync` and `verify` refuse a `--backend` that does not exist.
- phlo: `phlo authz sync` counts the grants that it took away, too.
- phlo: `phlo authz sql` refuses statements together with `--stdin`. It ignored them.
- phlo: `phlo change live` and `phlo change undo` with `--json` ask for `--yes`, like every
  command that replaces something. They went ahead without it.
- phlo: `phlo restore BACKUP --service NAME` is refused. It ignored the name and would have restored
  everything.
- phlo: `phlo try run MODEL --partition` says when the model has no partitions, or when the value is
  not a day. It showed a Python traceback, or built nothing for the day `banana`.
- phlo-catalog-plugin: `phlo catalog status`, `sync` and `export-yaml` say in one line that the
  service does not answer, or why it refused.
- phlo-dagster, phlo-airflow, phlo-dbos: `phlo materialize ASSET --select OTHER` is refused. It
  built only the selection.
- phlo-dagster: `phlo materialize --no-contract-refresh` is refused with Write-Audit-Publish on, and
  phlo-dbos refuses `--timeout` without `--wait`. Both did nothing.
- phlo-sling: `phlo sling run --replication FILE` refuses `--source`, `--target`, `--stream`,
  `--object` and `--mode`, which it ignored.
- phlo: `phlo workflow create` says what is wrong with a `--field` or `--cron`, and checks the
  schedule. It refuses `--api-base-url` with `--source-kind partitioned-sql`, which has none.
- phlo: `phlo doctor --security` refuses `--verbose`, which it ignored.
- phlo: `phlo storage clear` without `--yes` ends with exit code 2 in a script, like other commands
  that delete something.
- phlo: a failed `phlo plugin install` shows whole lines of the reason.
- phlo: `phlo authz sql` in a project without access files names the command that writes them.
- phlo-transform: `phlo transform use` no longer tells a project without Dagster to restart Dagster.

### Security
- phlo: with regulated mode on, `phlo authz sql`, `phlo change live` and `phlo change undo` ask
  whether the person may do that. They let everybody through.
