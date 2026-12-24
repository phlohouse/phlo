### Changed
- development: the slow live-stack checks and the release build run on `main` after
  a merge, one run at a time, and a red run opens an issue that names the merges;
  the label `slow-checks` runs them on a pull request
