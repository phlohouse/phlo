### Removed
- phlo: remove `phlo authz revert`, which worked for one service of four and needed ids that no
  command showed. Change the rules back and run `phlo authz sync` instead.
- phlo: remove `--environment` from `phlo authz plan`, `sync` and `verify`. It did nothing.

### Fixed
- phlo: `phlo authz plan` shows the services that it could not ask, and exits with 1 for them.
- phlo: `phlo authz plan`, `sync` and `verify` refuse a `--backend` that does not exist.
- phlo: `phlo authz sync` counts the grants that it took away, too.
- phlo: `phlo authz sql` refuses statements together with `--stdin`. It ignored them.
- phlo: `phlo change live` and `phlo change undo` with `--json` ask for `--yes`, like every
  command that replaces something. They went ahead without it.
- phlo: `phlo restore BACKUP --service NAME` is refused. It ignored the name and would have restored
  everything.

### Security
- phlo: with regulated mode on, `phlo authz sql`, `phlo change live` and `phlo change undo` ask
  whether the person may do that. They let everybody through.
