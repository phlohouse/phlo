### Added
- phlo: `phlo.cli.show`, which gives the commands of your own packages the same look as phlo's. The plugin API reference has an example

### Changed
- phlo: every command prints in one look. A command that takes a while shows its steps, and takes them away once it worked. Then come the result, a few facts and the next commands. A step that fails stays, with its reason. Process ids, file modes and the output of other tools are behind `--verbose`. What `--json` prints is the same as before
- phlo: `phlo run` ends with what it loaded: the days, the rows and the checks. When it fails, it says why, where, and which command shows more
- phlo: a command that works inside a container prints as it would on your computer, with colours, steps and tables that fit the terminal
- phlo: errors begin with what is wrong, without the word "Error"

### Fixed
- phlo: internal event names no longer appear between the lines of a command
- phlo-dagster: `phlo run` says when nothing went live because the run failed, and why it failed
