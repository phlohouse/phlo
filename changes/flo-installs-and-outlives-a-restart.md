### Added
- phlo-observatory: Flo offers to add a tool or install Python packages when a job
  needs them. The card shows what the project gets, and Flo carries on afterwards
- phlo: `phlo packages install` takes several packages and any Python package. `--check`
  shows what would change, and `--restart` starts again what reads the packages

### Fixed
- phlo-observatory: when an action makes phlo start again, the chat waits and carries
  on by itself. What you approved is done once, and the steps after it are done too
