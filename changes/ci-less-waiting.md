### Changed
- ci: each workspace test job loads only its own test files instead of all of them
- ci: optional live-stack lanes start after a pull request's required checks have
  finished, so they no longer take runners from them
- ci: the merge queue does not repeat package tests that the pull request passed
  on the identical code
- ci: a change to a local action that no release uses no longer starts the release
  rehearsal
