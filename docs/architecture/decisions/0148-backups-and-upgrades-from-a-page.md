# ADR 0148: Backups and upgrades from a page

## Status

Accepted (2026-12-23).

- Decision owner: phlo project maintainers
- Applies to `phlo.hostjobs`, `/api/v1/host-looks`, `phlo backup status`, `phlo backup remote`, `phlo restore --keep-current`, `phlo upgrade status`, how backups, restores and upgrades wait for services, and Observatory's Backups and Upgrades pages.

## Context

[ADR 0146](0146-a-helper-on-the-host.md) lets a page ask the host to change something. A page about backups or upgrades must first show how things are. The answer is on the host: the backup files, the scheduler, the packages. The API runs in a container and cannot see them.

A lakehouse with a service that was already broken had a second problem. A restore put all data back, then reported a failure and left everything stopped, because that one service did not start.

## Decision

1. **A page can ask the host to look.** A look is an entry of `phlo.hostjobs.kinds` that only reads. It runs beside other jobs, changes nothing, and is not in the job list. The helper keeps the last answer, and the API returns it with its age. A page can show the last answer when the helper is not running, and says how old it is.
2. **A look is the command's own `--json` answer.** `phlo backup status --json` and `phlo upgrade status --json` hold what the pages show.
3. **Looking for a newer phlo happens when someone asks.** An administrator who opens the Upgrades page asks. The page then looks, unless the last answer is less than ten minutes old, or less than an hour old when it found something newer. It also looks when they come back to it after that time. No other page contacts a package index, and nothing does while nobody has the Upgrades page open.
4. **An upgrade can only apply the plan that was shown.** The page sends the plan's code. If the project changed since, the upgrade refuses.
   Without containers, the plan is the lock file with the newer packages, and the upgrade installs that one. It shows phlo's release notes between the two versions. Git fetches only those, when someone looks.
5. **A service is waited for if it answered before.** This holds for a backup and an upgrade. A restore waits for the others for one minute. A service that was broken before does not make the work fail. The result names it. Going back to the release before is done once its files and data are back. A service that then stays down is named.
6. **A copy to a bucket is tried before it is turned on.** `phlo backup remote on` writes, reads and deletes a small file. If that fails, or if a lock was asked for and the bucket has none, nothing changes.
7. **Going back can keep today's data.** `phlo restore --keep-current` makes a backup first and checks it. If that backup is damaged, nothing is replaced. The page always offers it.

## Consequences

- Only administrators can look, because the answer holds paths and the names of buckets.
- An upgrade takes the API and Observatory offline. The helper goes on, and the page finds the job again.
- Release notes that cannot be read, for example without Git or a network, never stop an upgrade. The plan says so.

## Alternatives considered

- **Mount the backups in the API's container.** Rejected: a fault in the API would then give away every backup, with the passwords in it.
- **Look for a newer phlo once a day.** Rejected: a lakehouse should not contact the internet unless someone asks.
- **Look only when someone presses a button** (this was the rule until 2026-12-27). Rejected: until someone pressed it, the page said that an old phlo was the newest, because of a check from hours before.
