### Added
- phlo: `phlo services boot enable` starts a project's services when the machine starts, without administrator rights (ADR 0183)
- phlo: `phlo backup` and `phlo restore` work on a project without containers, with the same schedule, bucket and checks (ADR 0183)
- phlo-observatory: the Backups page works on a project without containers
- phlo: `PHLO_PII_HASH_KEY` is made by the first load that needs it on a project without containers

### Fixed
- phlo: a service that runs without a container no longer keeps the terminal open that started it, so `ssh server phlo services start` ends
