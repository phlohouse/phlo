# ADR 0144: A version of the project goes live between runs, in the folder that runs

## Status

Accepted (2026-12-23).

- Decision owner: Phlo project maintainers
- Applies to `phlo deploy`, `phlo.deploy`, `phlo.runs.code_version`, the `CodeDeployOrchestrator` capability, and the orchestrator packages that implement it.

## Context

Every service mounts the project's folder, so whatever is in that folder is live. Changing it with `git pull` could mix two versions inside one running job, load a version that does not import, and leave nobody able to say which code made a number. Staging promotion covers one stack only, needs a second code location, and cannot go back.

## Decision

1. **A version is a git commit, and the folder stays the one place that runs.** There is no second folder, image or registry to keep in step. A deploy checks out another commit in the live folder, and refuses when that would lose uncommitted work.
2. **The version is loaded in a git worktree first.** The copy sees the project's untracked files in `.phlo` through links, with its own packages when the version locks other ones. Most mistakes stop here, before anything live is touched.
3. **Runs are held, not stopped.** One file, `.phlo/deploy/hold.json`, says that a deploy is at work. Commands that start runs take a lock each, so a deploy waits for those that began earlier and later ones are refused. Then the orchestrator is held, last, because a command may still need it to start its next run.
4. **Core names no orchestrator.** `CodeDeployOrchestrator` says which services only start runs, what still runs, how to let runs start again, and how to load the project where it runs:
   - DBOS: its worker sees the hold, starts nothing, and records that it has stopped;
   - Dagster: the daemon is stopped, so runs wait in the queue while the ones in progress end;
   - Airflow: each DAG's limit of active runs is set to 0. Pausing would also keep the remaining tasks of a current run from starting, so that run would never end.
5. **A failed deploy undoes itself.** The hold ends only after the project has loaded where it runs. If it does not, the folder returns to the version before. If the command is killed half-way, a record of what was under way stays, no run starts, and `phlo deploy --back` undoes it.
6. **Going back is code only.** Tables keep their rows and columns. The command lists the tables written since, because undoing data is a decision for the person who knows them.
7. **Every run says which version it ran.** The mark is read from git once per process and written with the run's first event. It does not depend on `phlo deploy`, and a folder with uncommitted changes says so.

## Consequences

- Nothing runs while the services restart, about half a minute with containers.
- The version's committed `.phlo/docker-compose.yml` decides its services: a service it adds is started, and one it no longer has is stopped.
- Another Phlo release or another orchestrator is refused, since both change more than code. `phlo upgrade` stays the way to change the release.
- An orchestrator that does not implement the capability cannot be deployed to, and says so.

## Alternatives considered

- **A folder per version with a link to the live one.** Rejected: services mount the folder, tools and people work in it, and every untracked file would have to follow.
- **An image per version.** Rejected: it needs a registry, and a puddle has no containers.
- **Changing the folder without waiting.** Rejected: Python imports late, so a running job would mix both versions.
- **Restoring tables on the way back.** Rejected: it would drop rows that good runs wrote meanwhile.
