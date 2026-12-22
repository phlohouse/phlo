### Changed
- ci: each workspace test job loads only its own test files instead of all of them
- ci: optional live-stack lanes start after a pull request's required checks have
  finished, so they no longer take runners from them
- ci: the merge queue does not repeat package tests that the pull request passed
  on the identical code
- ci: a change to a local action that no release uses no longer starts the release
  rehearsal
- ci: the storage contracts run two at a time, and the installed-package checks use
  the MinIO image the job already built when their build files are identical
- cli: commands read YAML and the list of installed packages much faster, so
  `phlo services init` and `phlo services upgrade` take about half the time
- dagster: starting a step no longer scans every live object with a function call,
  which took about 0.3 seconds per step
