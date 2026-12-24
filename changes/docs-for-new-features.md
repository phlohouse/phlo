### Added
- docs: guides to watch the lakehouse in a terminal with `phlo monitor`, to use phlo in scripts, and to keep track of a problem as an incident
- docs: a page that says what each page of Observatory is for
- docs: data products in Observatory, a branch from an earlier commit, how much runs at once, and the optional parts that a plugin for tables, queries or runs can have

### Fixed
- phlo: a misspelled command with `--json` reports its error as JSON
- phlo: `phlo migrate stack` in a script stops and says to pass `--yes`, like other commands, and no longer waits for an answer
- phlo: `phlo authz sql --check` says first that nothing has changed yet
- phlo-monitor: the tables that a model reads, and the ones that read it, are separated by commas and no longer run together
- phlo-observatory: resolving an incident and loading a table in full no longer say that a second sign-in step is needed in a project that does not ask for one
- docs: the user of a project without sign-in is an administrator and can also change settings and access
