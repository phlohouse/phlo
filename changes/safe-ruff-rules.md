### Changed
- development: enable high-signal Ruff rules (`PLE`, `ISC002`/`ISC003`, `TC004`/`TC005`, `RUF006`/`RUF015`/`RUF019`/`RUF100`, `PERF102`, `FURB`, and blocking-call `ASYNC2xx`) and clean up existing violations across the repository
- phlo-api: check the folders and changed files of staging in a worker thread, so a slow disk does not hold up other requests
