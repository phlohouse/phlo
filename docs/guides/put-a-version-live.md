# Put a version live, and go back

`phlo deploy` puts one version of your project live. It checks the version first, waits for running jobs to finish, and returns to the old version if the new one does not work. Every run is marked with the version it ran, so you can see which code made a number.

A version is a git tag or commit. `phlo deploy` works on every [stack](choose-your-stack.md) and with every orchestrator.

## Before you start

- The project is a git repository of its own, with everything committed: `git init && git add -A && git commit -m "First version"`.
- You run the commands in the live project's folder, on the machine where it runs. For a project on [a machine that sleeps](run-a-puddle-on-fly.md), run them on your own computer. They then change the project on that machine.
- If your project uses other Python packages than Phlo's, `uv.lock` is committed too.

## 1. Name a version

Where you write your code, test it, commit it and give it a tag:

```bash
git commit -am "Count refunds"
git tag v12
git push --tags
```

## 2. Put it live

In the live project, get the tag and deploy it:

```bash
git fetch --tags
uv run phlo deploy v12
```

```text
Checking v12 in a separate copy

v12 loads, with 14 assets. It replaces v11 and changes 2 files:
  changed  transforms/gold/daily_revenue.sql
  added    workflows/ingestion/refunds.py
Running jobs finish first. New ones wait until the version is live.

Put v12 live? [y/N]: y
Waiting for dlt_orders (run 4f0a91c2)
Stopping dagster, dagster-code, phlo-api
Changing the project's folder to v12
Starting dagster, dagster-code, phlo-api
Loading the project where it runs
Loaded 14 assets

v12 is live. Every run from now on is marked with it.
Return to the version before it with: phlo deploy --back
```

What happens to your jobs:

- A job that is running finishes on the old version. Phlo waits up to an hour for it. Change that with `--wait-minutes`. If time runs out, nothing changes.
- A job that becomes due meanwhile waits, and then runs on the new version.
- `phlo materialize` and other commands that start jobs are refused until the version is live.

If the new version loads in the check but not where it runs, Phlo puts the old version back and shows the error.

To see what would change and stop there, add `--dry-run`. In a script, add `--yes`, since nobody is there to answer.

## 3. Go back

```bash
uv run phlo deploy --back
```

This returns to the version that was live before, with the same checks. Run it again to go back one more.

**Going back changes the code, not the data.** Rows a bad version wrote stay, and so do columns it added. The command lists the tables written since that version went live, so you know which ones to look at:

```text
Written since v12 went live. Going back changes no data:
  daily_revenue  3 runs, last 2026-12-23 09:55
```

To repair them, run them again on the old version, for example with `phlo materialize daily_revenue --partition 2026-12-22`. If a table cannot be rebuilt, [restore a backup](back-up-and-restore.md).

## 4. See what is live

```bash
uv run phlo deploy --status
```

```text
v12 is live since 2026-12-23 09:40, put live by ana
Written since: dlt_refunds, daily_revenue
Before it:
  v11  live since 2026-12-16 14:02
  v10  live since 2026-12-09 10:15
Return to v11 with: phlo deploy --back
```

`phlo logs --runs` shows the version of each run. When a job fails, `phlo why` says if the code is another version than in the last good run. Runs are marked this way in any project with a git commit, whether or not you use `phlo deploy`. If you had changed files without committing them, the mark says `with uncommitted changes`.

## When it refuses

| It says | Do this |
|---|---|
| The project has uncommitted changes | Commit them, or put them away with `git stash`. A deploy would lose them. A deploy does keep the roles that people got in Observatory since the last version. |
| `access/roles.yaml` changed in the folder and in the version too | Make one file that has both changes. Commit it and deploy again. To use only the roles in the version, add `--replace-roles`. |
| The version does not load | Fix the error it shows and make a new version. Nothing was changed. |
| The version uses another Phlo release | Change it with [`phlo upgrade`](upgrade-phlo.md), which also takes care of the services and their data. A project without containers, such as a puddle, does not have this limit: Phlo makes a backup and changes the release. |
| Going back would bring back an older Phlo release | Restore the backup that was made before the change. The older release may not be able to read what the newer one wrote. |
| The version changes `pyproject.toml` and has no `uv.lock` | Run `uv lock`, commit `uv.lock`, and deploy that. |
| The deploy stopped half-way | The command was killed or the machine went down. No job starts until you run `phlo deploy --back`. |

## What a deploy does not change

- Tables, views and files that jobs wrote.
- Secrets and other files that git does not track.
- The Phlo release, in a project with containers.
- The orchestrator. A version that uses another one is refused.

## Related

- [Try a model change](try-a-model-change.md) to see which rows an edit changes before you deploy it.
- [Run Phlo in production](run-in-production.md)
- [Recover a failed run](recover-a-failed-run.md)
- [Commands](../reference/cli.md)
