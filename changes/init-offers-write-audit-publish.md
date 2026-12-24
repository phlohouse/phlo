### Added
- phlo: `phlo init` asks whether to turn on write-audit-publish when the
  project's catalogue declares branches, whichever package provides it; it stays
  off unless you say yes, and `--wap` or `--no-wap` answers in a script
- phlo: `phlo services add` and `phlo doctor` say when a project can turn on
  write-audit-publish and has not

### Fixed
- phlo: `phlo migrate stack` refuses to move a project that uses
  write-audit-publish to a stack without branches, where its runs would be refused
