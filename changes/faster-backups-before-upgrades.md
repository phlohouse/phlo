### Added
- phlo: `phlo backup create --leave-stopped` does not start the services again after the backup, for a change that needs them stopped

### Changed
- phlo: Backups compress a project's files on all processor cores, which was most of the time a backup took without containers
- phlo: An upgrade stops the services once, before its backup, and starts them once, when it is done. Before, they also ran for a moment after the backup, and what a schedule loaded then was not in it
- phlo-transform: Backups leave out phlo's own transform program, which phlo downloads again when it is missing
