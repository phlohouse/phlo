### Fixed
- phlo-api: the run-log regex filter no longer counts the time its worker takes to start against the evaluation deadline, so the first filter on a slow or busy host no longer fails with `regex_evaluation_timeout`
