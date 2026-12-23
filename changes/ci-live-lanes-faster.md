### Changed
- ci: the live-stack lanes no longer compress the images they build and run
- ci: a release rehearsal on a pull request builds three images at a time, which
  leaves runners for the checks a merge waits for
- ci: `make check-quick` finds skips and suppressions without a reason, and installs
  the Observatory's npm packages when they are missing

### Security
- monitor: the terminal screen is built with Go 1.26.12, which fixes 30 vulnerabilities
  in Go's standard library
- images: the vulnerability scan sees the packages installed in the API, Dagster,
  Airflow and DBOS images, which the leftover download cache hid from it
