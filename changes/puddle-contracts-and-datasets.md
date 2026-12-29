### Fixed
- phlo: make `phlo contracts` and `phlo products`, and the dataset pages of the
  API, work on a project without containers. Their records are in
  `.phlo/state/records.sqlite` there, and no longer need PostgreSQL
- phlo: say in `phlo contracts check` that a table has no snapshot yet, or had
  one schema so far, instead of counting snapshots
- phlo: a settings error no longer tells a project without services to start them
- phlo-postgres: find the same dataset states from the host and from a
  container. The record belongs to the project's name, not to the path of its folder
- phlo-postgres: commands that look for a setting, such as `phlo storage undrop`,
  work on a project without containers that never had a PostgreSQL
