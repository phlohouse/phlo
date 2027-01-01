# Upgrade phlo

`phlo upgrade` moves a project to a newer version of phlo. It makes a backup first, then updates the packages, the services and your data where needed. If a step fails, it puts everything back as it was.

The services are down for a few minutes while it runs. Scheduled runs wait from the backup until the new version is up.

You can also do this in Observatory. Open **Lakehouse**, then **Upgrades**. phlo looks for a newer version [once a day](upkeep.md), and Home says when there is one. The page also checks when you open it. It shows the release notes and what would change in your project. You can upgrade from this page, and you can go back to the old version later. The upgrade runs outside Observatory's pages, so it continues while they are offline. Only administrators can see the Upgrades page.

The steps below are for a project whose services run in containers. A project without containers, such as a puddle, needs two commands. The first shows the newer packages and what is new in phlo, and installs nothing:

```bash
uv run phlo upgrade plan
```

The plan ends with the second command. It makes a backup, installs exactly the packages that the plan showed and starts the services again:

```bash
uv run phlo upgrade packages <token>
```

Without the token, it installs the newest packages without showing them first.

If your `pyproject.toml` installs phlo from GitHub, for example `phlo[puddle] @ git+https://github.com/phlohouse/phlo`, phlo only looks at GitHub and never at its releases. To move your project to the releases, add `--released`, then run the command shown at the end of the plan:

```bash
phlo upgrade plan --released
```

This removes the GitHub addresses of phlo's packages from `pyproject.toml`. If the upgrade fails, they are put back. phlo refuses if the newest release is not newer than the version you have.

If the phlo in your project is too old to know `--released`, and you don't have the phlo program, put `uvx --python 3.14 --from 'phlo[puddle]'` in front of both commands.

For a project on [a machine that sleeps](run-a-puddle-on-fly.md), upgrade the project on your own computer, commit `uv.lock`, and run `phlo deploy HEAD`. The machine makes a backup before it changes the release.

## Before you start

- Run the commands in the project's folder. It needs a `uv.lock` file. If there is none, run `uv sync` first.
- Commit your changes to git.
- Have enough free disk space for a full backup.

If your tables are in [your own bucket](keep-tables-in-your-bucket.md), the backup does not include them. Turn on versioning for the bucket first.

## 1. See what will change

```bash
uv run phlo upgrade plan
```

This changes nothing. It shows what is new in phlo since your version, lists the packages, files and services that will change, and ends with the command for the next step, which contains a code. To choose a version, add `--to 0.20.0`.

These release notes cover only the tools that your project has. phlo reads them with Git from the repository it comes from. If it cannot read them, the plan says so, and you can still upgrade.

If your version of phlo is too old to have this command, use the newest one:

```bash
uvx --python 3.14 --from 'phlo[defaults]' phlo upgrade plan
```

If the plan says it is blocked, it also says why and what to do. The usual reasons:

| The plan says | Do this |
| --- | --- |
| Your version is too old to upgrade directly | Upgrade to the version it names first, for example with `--to '0.19.*'`. Then plan again. |
| You changed a file that phlo generated | Move your change into `phlo.yaml`, so that phlo does not have to overwrite the file. |
| A storage service needs a step of its own | Run the command it names, then plan again. |

You can upgrade directly from the two releases before the new one. For example, 0.20 upgrades from 0.18 and 0.19.

## 2. Upgrade

Copy the command from the end of the plan. It looks like this:

```bash
uv run phlo upgrade apply <token>
```

It makes a backup, upgrades, starts the services again, and checks that no table is missing or has fewer rows than before. Loads that run during the upgrade are fine.

If your version is older than 0.21, the upgrade also moves your code from `workflows/` into [a folder for each domain](../concepts/how-phlo-works.md#one-folder-for-each-domain). The plan lists every file that moves. To see each changed line first, run `phlo migrate domains --diff` with the new version. In a project without containers, the first start with the new packages moves the code, also when you upgrade from Observatory. If the services do not start, the files go back to their old places.

A service that was not answering before the upgrade is not waited for. The plan names it.

If a step fails, phlo goes back to the old version by itself and names the step. Fix the cause and run the same command again.

## 3. Check it

```bash
uv run phlo upgrade status
uv run phlo doctor
```

Load something and look at the result. Then commit `pyproject.toml`, `uv.lock` and `phlo.yaml`.

## Go back

```bash
uv run phlo upgrade rollback <token> --confirm <token>
```

This restores the backup from before the upgrade, so **everything loaded since then is lost**. `phlo upgrade status` shows the token.

phlo keeps the backup until you delete it from `.phlo/backups/`.

## If it does not work

| Problem | Do this |
| --- | --- |
| You want to look at a failed upgrade before phlo undoes it | Add `--no-rollback` to `apply`. Undo it later with `phlo upgrade rollback`. |
| Going back also failed | The error names the backup and the saved files. Nothing in them is lost. Fix the cause and run the rollback again. |
| The computer went off during the upgrade | `phlo upgrade status` says `interrupted`. Go back with `phlo upgrade rollback`, then upgrade again. |
| You upgraded the packages yourself, and a service now asks for a migration | Run `uv run phlo migrate database apply`. |
| You upgraded the packages yourself, and phlo refuses `phlo.yaml` | Run `uv run phlo migrate config --write`. |

## Related

- [What an upgrade does](../reference/upgrade-details.md) for each step, and for running them by hand.
- [Back up and restore](back-up-and-restore.md)
- [Stability policy](../reference/stability-policy.md) for what can change between releases.
