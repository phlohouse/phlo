### Added
- phlo-kafka: a consumer takes `cron`, `freshness_hours`, `max_runtime_seconds`,
  `max_retries` and `retry_delay_seconds`

### Fixed
- phlo-sling: `pii` also covers source columns in capitals. Their original values were
  stored before
- phlo-sling: a load no longer asks for the password of an installed service that it does
  not use
- phlo-sling: UUID columns load a second time, and other widths of a decimal or time are no
  schema change
- phlo-sling: errors say what went wrong, and results have the number of rows
- phlo-sling: `build_partition_where` keeps the time of a window's start and end
- phlo-kafka: keep fields that the first message of a batch does not have
- phlo-kafka: an empty message, or one that is not JSON or has no key, no longer blocks a topic
- phlo-kafka: a misspelled topic or a broker error fails the run instead of loading nothing
- phlo-kafka: messages count as dead letters only when the broker has confirmed them
- phlo-airbyte: a lost answer no longer fails a run, and a run joins a sync that is under way
- phlo-airbyte: `phlo airbyte sync` checks permissions in regulated mode
