### Changed
- phlo: `phlo plugin install NAME==VERSION` stops when another version was released with your phlo; before, it installed that other version without a word
- phlo: `phlo migrate run` also refuses a CSV with rows shorter than its header, two columns of one name, or no header
- phlo: `phlo plugin create` refuses names that cannot be a package, such as `1st` or `a--b`

### Fixed
- phlo: `phlo upgrade apply` holds scheduled runs from the backup on, so going back never loses what one loaded in the meantime
- phlo: `phlo plugin list` and `phlo plugin inspect` show the installed plugins, and `phlo plugin update` finds newer versions
- phlo: `phlo plugin check` reports plugins that do not load
- phlo: a new service plugin made with `phlo plugin create` works; before, it stopped every `phlo services` command. A new hook plugin loads
- phlo: `phlo plugin list --all` and `phlo plugin search` find ingestion, hook and resource plugins by `--type`
- phlo: `phlo migrate decorators-2026-05 --write` changes no file when one of them cannot be read
- phlo: `phlo deploy --status` names the version that `phlo deploy --back` returns to
- phlo: `phlo deploy` checks a version that uses a package from a folder beside the project
- phlo: `phlo backup pitr` on a project without containers changes nothing and says what to use instead
- phlo: a backup schedule that never comes, such as 30 February, is refused
- phlo: the command to restore a backup made with `--target`, and the commands to go back after a failed upgrade, are complete
- phlo: on a project without containers, `phlo upgrade plan` points to `phlo upgrade packages`
- phlo: a regulated project without access rules gets an error that says so, instead of a traceback
