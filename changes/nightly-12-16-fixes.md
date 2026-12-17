### Fixed

- A WAP publication interrupted by a crash now finishes when main still sits on
  an earlier run's publication commit; it was left "merge outcome unknown".
- The Trino preview entrypoint no longer uses GNU-only `head -n -1`, which
  failed on macOS hosts.
