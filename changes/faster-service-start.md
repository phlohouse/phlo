### Changed
- phlo: every service with a healthcheck is probed every second while it starts (`start_interval`), so services that wait on it start as soon as it is ready instead of up to 30 s later; `phlo services start` on a default stack goes from about 70 s to about 53 s
