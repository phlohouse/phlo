### Changed
- development: optional checks start only when no pull request or merge queue
  entry is waiting for its required checks
- ingestion: `phlo` commands no longer load dlt in projects that don't use it
- cli: commands write YAML with a faster emitter; long quoted strings in generated
  files may wrap at different columns
