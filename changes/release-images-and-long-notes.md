### Fixed
- ci: a release tags the Airflow and DBOS images with the version that their service files
  ask for, so a new project can pull them.
- ci: a release whose notes are too long for GitHub shows the first part and links to the rest,
  where publishing used to stop at its last step.

### Changed
- docs: the release guide says that PyPI holds three pending publishers for each person, and
  how to create more new projects than that before a release.
