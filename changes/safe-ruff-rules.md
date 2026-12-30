### Changed
- development: enable high-signal Ruff rules (`PLE`, `ISC002`/`ISC003`, `TC004`/`TC005`, `RUF006`/`RUF015`/`RUF019`/`RUF100`, `PERF102`, `FURB`, and blocking-call `ASYNC2xx`) and clean up existing violations across the repository
- phlo-api: offload `Path.resolve()` in `v1_staging` to `asyncio.to_thread` so the async handler does not block the event loop
