### Added
- phlo-github: new package that makes GitHub issues from problems, and from what people ask for
- phlo-jira: new package that does the same in Jira
- phlo-observatory: "Create issue" on a problem, which then links to the issue. With a tracker connected, the page of a table also lets people ask for something new
- phlo-api: `/api/v1/issue-trackers`, `/api/v1/issues` and `/api/v1/problems/{problem_id}/issue`
- phlo: the capability `issue_tracker`, so that other packages can connect a tracker

### Changed
- phlo: `compare_columns` of a catalogue's branches returns a `TableDifference`, which also says whether both branches have the same rows

### Fixed
- phlo-observatory: merging a branch no longer offers a choice of columns that cannot work because both branches loaded rows. It says so, and what to do
- phlo-observatory: a link to a problem opens the page that says most about a failed load
