### Added
- api: list the days that a run of a job can be for, with `GET /api/v1/jobs/{job_id}/partitions`
- observatory: run a cancelled run again
- observatory: say what to do about a new column in the source: add it to the schema, let the
  table evolve, or leave it out

### Changed
- api: refuse to start a job for a day that it does not have. The Run dialog says which days there
  are, which one an empty field means, and which tables are updated
- api: keep an incident when phlo may not send its alert or pause its schedules, and say why on its
  page
- access: allow the administrator of a local project to send alerts and manage services

### Fixed
- observatory: a failed day stays a problem until that day has loaded, and says which days are
  missing
- observatory: a table that fails for another reason now is not called fixed, and one that failed
  again is not called loading
- dlt: a day whose source returns an empty data frame is an empty day, and no longer fails on a
  missing column
- observatory: show what happens to an incident that you own in your notifications
- observatory: name only the tables of your own teams under My teams
- observatory: show the lines of the log about the table that failed
- observatory: list an error as unusual when its run worked in the end, and count only the lines
  that match the search, team and service
- observatory: say which schedules an incident paused, or that there was nothing to pause
- observatory: leave out the branch and the check of an incident that has none, and the branch
  decision in a lakehouse without branches
- observatory: name the exported files that a change reaches
- observatory: say that a run is being stopped as soon as you cancel it
- observatory: answer with 404 and a page that says so for a run, job, change or incident that does
  not exist
- observatory: give the day of older failures, name schedules by their times, and use the project's
  time zone in notifications
- observatory: show when a table was loaded on Home at smaller widths, and open the timeline on a
  phone at today
- evidence: allow several first runs at the same time to open a new store of run evidence
