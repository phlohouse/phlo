### Added
- phlo-observatory: every command that a page shows has a button that runs it on
  the lakehouse's computer and shows what it says, also with terminals off. The
  commands that an answer names next have the button too
- phlo-observatory: start phlo's helper from the page in a project without
  containers
- phlo: add `phlo upgrade packages`, which moves a project without containers to
  the newest packages with a backup first, and puts the old ones back on failure
- phlo: add `phlo storage clear`, which deletes what a removed tool left, or what
  no project on the computer uses

### Changed
- phlo: a terminal in Observatory opens with the project's Python environment
  active, so `phlo` works there without `uv run`
- phlo: `phlo services upgrade --output` prints the command that applies the plan

### Fixed
- phlo: `phlo why` offers to build again what failed, not what ran first, and
  offers `--diff` only where there is an earlier good run to compare with
- phlo-observatory: a lakehouse without containers no longer shows the command
  that adds a sign-in page, which cannot work there
