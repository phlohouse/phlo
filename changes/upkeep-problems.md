### Added
- phlo: Flo can look into new problems by itself. `phlo upkeep set look-into`
  or the Upkeep page turns this on. It looks once at each problem, sees no
  rows and changes nothing
- phlo: phlo can make an issue in GitHub or Jira about a problem that nobody
  took, and close that issue when the problem is over. Turn this on with
  `phlo upkeep set make-issues` and `phlo upkeep set close-issues`
- phlo-observatory: the Upkeep page shows what phlo does about problems, and
  turns it on and off
- phlo-github, phlo-jira: phlo can close an issue and say why

### Changed
- phlo: an issue tracker from another package now needs a `close` method
