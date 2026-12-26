### Added
- observatory: show memory and Restart on the Services page for services that run as
  processes, not only for containers
- observatory: say "Dropped" in the list of tables beside a table that was dropped
  in the last 30 days

### Changed
- phlo: refuse `phlo services add` for a tool that can do nothing on the stack, such
  as Superset on a pond, and say so on the Tools page
- observatory: say in plain words what loading a CSV file on a branch of its own
  does, and offer "Make a table" beside it for a file that is already uploaded
- phlo-dlt: say what a value broke in words, such as "is not more than 0", instead of
  the raw check

### Fixed
- observatory: name people in Notifications, incidents, Services, Query and loads
  instead of showing the ids of their accounts
- observatory: list the errors of services that run as processes under Unusual on Logs
- phlo-api: count the problems in service logs whose lines have no date, and show the
  error of a traceback instead of its first line
- phlo: run `phlo query` and `phlo semantic query` on a stack started with
  `phlo services start --native`, where they said that phlo-api is not running
