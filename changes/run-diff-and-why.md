### Added
- phlo: `phlo why <asset or run>` says why an asset or a run failed: the recorded error and where it was raised, then, labelled as guesses, the numbers furthest from normal and warnings seen for the first time, then whether anything was written and what to run next. It reads the project's run journal and needs no service
- phlo: `phlo logs --run <id> --diff` compares a run with the last good run of the same steps: what is the same, what changed (judged against up to ten earlier good runs), what is new and what is missing
- phlo-dlt: the extract stage records how many rows and files it produced

### Changed
- phlo-dlt: a failed Pandera contract says how many rows failed ("1,430 of 5,000 rows failed") in its error; the failing values are not included

### Fixed
- phlo-dagster: a step retried inside a run reports each retry as its own attempt. Every retry used to log "Hook failed: core.core_run_evidence ... replayed with different attempt or payload"
- phlo: an error of an immutable type (such as a failed Pandera contract) raised inside an asset is reported as itself, not as "TypeError: super(type, obj)"
