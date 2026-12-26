### Changed
- phlo-api: `GET /api/v1/admin/audit/records` gives the newest events first, with how many there are and everyone and everything they name; go on with `before`
- phlo: a backup has `phlo.yaml`, the files it includes and `access/` in it, and a restore puts them back

### Fixed
- phlo-observatory: the audit log finds every event, however long the log is, and says so when nothing is being recorded
- phlo-api: a page that only asks what someone may do no longer fills the audit log with changes that nobody made
- phlo-api: the audit log says what was done, such as which password was replaced, and never its value
- phlo-observatory: while phlo's API does not answer, an open page stays with what it showed, the menu stays on the others, and every page goes on by itself when the API is back
- phlo-observatory: something that phlo's helper left half done says so instead of going on for ever, and every page that needs the helper offers to start it
- phlo-observatory: after a change, a page says that it is looking again while it still shows how things were before
- phlo-observatory: Backups says that this computer has no cron before someone fills in a time, and `phlo backup schedule status` says it too
- phlo-observatory: Settings asks before the menu takes someone away from changes that are not saved, keeps them when someone else saved first, and says which setting is wrong at that setting
- phlo: a wrong `assistant.address` is refused in words that say how an address starts
- phlo-dbos: a worker that was killed, gave up on a job or could not load the workflows writes that as a warning, with the date
- phlo-observatory: warnings and errors of services that run without containers are among the problems in Services and Logs
- phlo-observatory: a column that is hidden stays on the Personal data page, with a way to show it again
- phlo: a tool can say which providers it `needs`, so that the Tools page names only the stacks where it works
- phlo-observatory: making a role says when a table in it does not exist
- phlo: one service that does not get ready no longer keeps phlo's helper from starting, without which Backups, Settings, Tools and System health could do nothing
- phlo-observatory: the page of a service that keeps restarting shows what it wrote
- phlo-observatory: a table whose first load failed says that it has no rows yet, not that there is no such table
