### Changed
- phlo: `phlo plugin install NAME==VERSION` stops when another version was released with your phlo; before, it installed that other version without a word
- phlo: `phlo migrate run` refuses a CSV whose rows do not have as many values as the header has names, and names the line
- phlo: `phlo plugin create` refuses names that cannot be a package, such as `1st` or `a--b`

### Fixed
- phlo: `phlo backup prune` no longer deletes a good backup to keep a newer damaged one
- phlo: `phlo backup create` and `phlo restore` refuse a project whose data folder is a symbolic link before they stop or change anything; a restore used to stop half-way with files already gone
- phlo: `phlo upgrade apply` holds scheduled runs from the backup on, and no longer goes back, losing what was loaded, because a table got more rows in the meantime
- phlo: `phlo plugin list` and `phlo plugin inspect` show the installed plugins, and `phlo plugin update` finds newer versions
- phlo: `phlo plugin check` reports plugins that do not load
- phlo: a new service plugin made with `phlo plugin create` works; before, it stopped every `phlo services` command. A new hook plugin loads
- phlo: `phlo plugin list --all` and `phlo plugin search` find ingestion, hook and resource plugins by `--type`
- phlo: `phlo migrate run` with `write_mode: overwrite` empties the table when the file has only a header, and reads files that Excel saved as UTF-8
- phlo: `phlo migrate decorators-2026-05 --write` changes no file when one of them cannot be read
- phlo: `phlo deploy --status` names the version that `phlo deploy --back` returns to
- phlo: `phlo deploy` checks a version that uses a package from a folder beside the project
- phlo: `phlo backup pitr` on a project without containers changes nothing and says what to use instead
- phlo: a backup schedule that never comes, such as 30 February, is refused
- phlo: the command to restore a backup made with `--target`, and the commands to go back after a failed upgrade, are complete
- phlo: on a project without containers, `phlo upgrade plan` points to `phlo upgrade packages`
- phlo: a regulated project without access rules gets an error that says so, instead of a traceback
