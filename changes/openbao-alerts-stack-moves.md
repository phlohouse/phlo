### Changed
- phlo: `phlo services start`, `stop`, `restart`, `status` and `reset` take plain service names, such as `phlo services stop trino`
- phlo: `phlo config validate` no longer warns that the optional `infrastructure:` section is missing
- phlo: `phlo config validate` refuses a phlo setting in lower case under `env:`, which counted for some commands and not for others
- phlo-seaweedfs: SeaweedFS has a minute to finish open writes when it stops

### Fixed
- phlo: `phlo authz revert` undoes every change that `phlo authz sync` made, in each service; `phlo authz sync` prints the command to undo it
- phlo: `phlo services status`, `logs`, `exec` and `stop` work while the secret manager or the age key cannot be reached
- phlo: `phlo migrate stack` works for a project that keeps its secrets in OpenBao; before, the images of the new stack did not build
- phlo: a failed or undone `phlo migrate stack` leaves no files of the stack that it did not move to
- phlo: `phlo doctor` runs its other checks when the project's secrets cannot be read
- phlo: a broken phlo.yaml is named as the cause, not services that were never set up
- phlo: a project without containers is no longer told to start or set up services that it does not have
- phlo-alerting: stopping a service with phlo no longer sends an alert that it is unhealthy; a paused service does
- phlo-alerting: `phlo alerts on` with an empty address stops with an error
- phlo-sling: `phlo sling run` checks its options and connections before it downloads Sling
