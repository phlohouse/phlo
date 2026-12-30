### Added
- phlo-observatory: Home lists everything that needs someone: loads that failed, checks that fail without stopping a load, late tables and what people reported. Each has a page with who is on it, notes, and what to do
- phlo-observatory: anyone who can read a table can report a problem with it, from the page of the table. Others see there that somebody did
- phlo-observatory: "Check it again" runs a failing check without a load, and "Pause what's built from it" pauses the schedules that build from a wrong table until the problem is over
- phlo-observatory: the history of a table lists the problems it had, how long each took and who solved it
- phlo-api: `/api/v1/problems` lists problems, takes one, adds a note, pauses schedules, and reports and closes one
- phlo-mcp: `list_problems` and `get_problem`
- phlo: the alert `problem_reported`, for when somebody reports a problem with a table

### Changed
- phlo-observatory: a problem that phlo found closes by itself once the tables have loaded or the check passes. When it comes back, it shows the notes of the last time
- phlo-observatory: how a changed column goes into a merge is chosen where you merge the branch

### Removed
- phlo-observatory: the Incidents pages, with their kinds, severities, follow-ups and kept queries. Problems take their place. Incidents that a lakehouse already has are not kept
- phlo-api: `/api/v1/incidents`
- phlo-mcp: the tools for incidents
- phlo: four settings about incidents and who hears of them: opening one when a table is late, holding what is built from it, and telling owners and consumers. `alerts:` says who hears of what
- phlo-dagster: the sensor that opened an incident for a late table
