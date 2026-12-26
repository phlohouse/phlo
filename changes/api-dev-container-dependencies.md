### Fixed
- phlo-api: the development container (`PHLO_DEV_MODE`) installs what the workspace phlo itself depends on. Without that, a new dependency of phlo left out the orchestrator, and starting a run failed
- phlo-api: a run, retry, cancel or backfill that is refused because no orchestrator is installed answers 503 and no longer locks its target
