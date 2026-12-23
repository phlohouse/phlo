### Changed
- phlo-observatory: runs that are checked first are listed by their tables and part, in place of the name of their private copy
- phlo-observatory: merging a branch shows the checks and the try as two steps, and says beforehand when someone can't sign
- phlo-api: `/api/v1/action-availability` also covers signing and the staging actions, and `/api/v1/wap/runs` gives the tables and the part of a run

### Fixed
- phlo-api: bringing staging live no longer fails when the project is mounted twice, as it is in the containers that Phlo makes
- phlo-api: a branch lists only the tables that it changed itself, and not those that changed on main since
- phlo-api: a branch that was merged no longer looks as if it still has to be, and a rebase no longer repeats what was merged
- phlo-api: a run that someone approved or rejected stops asking for it right away
- phlo-api: the changes on a branch say who made them
- phlo-observatory: a run that is not live yet no longer has the mark of one that is
- phlo-observatory: Staging says how many checks passed, in place of "ready to run"
- phlo-observatory: a new branch no longer gets the name of its environment twice
- phlo-observatory: a due date stays the same day in every time zone
