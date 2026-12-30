### Added
- phlo-observatory: let Ask phlo look into a problem from the problem's own page. It
  says what is wrong and why, links to what that rests on, asks what only a person can
  know, and offers a fix that you can try on a private copy first.
- phlo-observatory: let Ask phlo write a first version of an issue and of a solution,
  and add facts to a report. A report also shows whether someone reported the same
  table already.
- phlo-api: keep what a person, a program or an agent found out about a problem
  (`POST /api/v1/problems/{problem_id}/finding`), and list what changed in a table's
  code in the last week (`GET /api/v1/problems/changes`).

### Fixed
- phlo-api: refuse to make an issue for a problem that is over.
- phlo-nessie: do not offer to take single columns between two tables that only share
  a name.
- phlo-observatory: say in the bell that someone made an issue or looked into a problem.
