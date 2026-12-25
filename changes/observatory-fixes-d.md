### Changed
- phlo-api: `GET /api/v1/admin/audit/records` gives the newest events first, with how many there are and everyone and everything they name; go on with `before`

### Fixed
- phlo-observatory: the audit log finds every event, however long the log is, and says so when nothing is being recorded
- phlo-api: a page that only asks what someone may do no longer fills the audit log with changes that nobody made
- phlo-api: the audit log says what was done, such as which password was replaced, and never its value
