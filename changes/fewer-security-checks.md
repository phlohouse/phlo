### Changed
- ci: Renovate opens a pull request for a vulnerable dependency once a fix
  exists, and the weekly image rescan covers only the MinIO image

### Removed
- ci: the daily dependency scan and its issues, the daily scan of vendor images,
  and the daily repeats of checks that already run on pull requests
