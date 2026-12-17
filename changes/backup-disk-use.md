### Fixed
- phlo: `phlo backup create` no longer writes every volume archive a second time into the container engine's log. The helper containers streamed whole volumes on stdout and Docker's default `json-file` log driver stored that stream again at about four times its size, which could fill the disk (on WSL 2, the Windows system drive) and crash the machine. Helpers now run with `--log-driver none`.

### Added
- phlo: `phlo backup create` checks free space at the target before stopping anything and refuses when the lakehouse does not fit (`--skip-space-check` starts anyway), and removes helper containers and unfinished sets an interrupted backup left behind.
