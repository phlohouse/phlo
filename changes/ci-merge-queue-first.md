### Changed
- development: optional checks start only when no pull request or merge queue
  entry is waiting for its required checks

### Performance
- ingestion: `phlo` commands no longer load dlt in projects that don't use it
