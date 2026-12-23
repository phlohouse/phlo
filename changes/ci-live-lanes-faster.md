### Changed
- ci: the live-stack lanes no longer compress the images they build and run
- ci: a release rehearsal on a pull request builds three images at a time, which
  leaves runners for the checks a merge waits for
- ci: `make check-quick` finds skips and suppressions without a reason, and installs
  the Observatory's npm packages when they are missing
