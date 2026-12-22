### Fixed
- `phlo backup create` returns once the services it stopped are ready again; before, it returned while some were still starting, so an API query straight after a backup failed with "Query engine is unavailable"
