### Added
- phlo: a helper on the host does what Observatory asks for, from a fixed list and only for administrators; `phlo services start` starts it, `phlo helper` shows, starts and stops it, and `helper: false` in `phlo.yaml` keeps it off
- phlo-observatory: the Services page says what each service does, how long it is up and its memory, and restarts one
- phlo-observatory: turn alerts on or off and send a test from the page of a table made from files
- phlo-alerting: `phlo alerts on` sends a test, keeps the address with the project's secrets and applies it in one step; `phlo alerts off` takes it back
- phlo: `expect_within_hours` for a table made from files; its pages and alerts say when no new file came in time
- phlo-api: `/api/v1/host-jobs`, `/api/v1/host-services`, `/api/v1/alerts` and `/api/v1/file-tables/{table}/expectation`

### Fixed
- phlo-observatory: columns of a table keep a readable width in a window about 1100 pixels wide
- phlo-observatory: the jobs list shows its groups again when all of them are closed
