### Added
- phlo: add the signed audit log and the run records to the pack that `phlo compliance export-evidence`
  makes. Its `contents.json` says how many records of each kind it holds and whether the log is intact

### Changed
- phlo: read the project's database through a running service when `phlo compliance export-evidence`
  can't reach it from the host, as in production

### Removed
- phlo: remove `phlo compliance export-evidence --without-signatures`; `--without-database` leaves
  out everything that only the database holds

### Fixed
- phlo: check the whole signed audit log, where it used to stop after 100,000 records
- phlo: say that regulated mode can't work in a project without containers when its access files are
  missing, instead of suggesting a command that can't help there
