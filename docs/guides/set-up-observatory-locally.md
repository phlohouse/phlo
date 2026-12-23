# Set up Observatory locally

Observatory is Phlo's web interface. It shows your tables, runs and checks, and lets you query data and start loads. New projects already include it. This guide shows how to open it, add sign-in, and fix the usual problems.

## Open it

From your project's folder:

```bash
uv run phlo services init
uv run phlo services start
```

`services init` writes the settings and is needed only the first time, or after you change `phlo.yaml`. `services start` waits until Observatory works, then prints its address, normally `http://localhost:3001`. Open that in a browser.

If Observatory is not ready within three minutes, the command fails and says what to check. Nothing is deleted. Fix the problem and run `phlo services start` again.

### Find your way around

| Area | What you do there |
| --- | --- |
| **Home** | See what needs someone, and how fresh the tables are. |
| **Data** | Find a table, look at its rows, checks and history, and add a source. |
| **Build** | Write queries, notebooks, models and metrics. |
| **Runs** | See what ran, why something failed, and the logs. Jobs, schedules and incidents are here too. |
| **Lakehouse** | See the services, people and access, the audit log and the settings. |

Press `Ctrl+K` (`⌘K` on a Mac) to go straight to a table, a page or an action.

A team is the `owner` you give a table. A table without one is counted under its `group`.

### Find a table

Open **Data**. Type part of a name, a column or a description, or pick a team on the left. Put the tables you use often in a list with **Add to a list**. Only you see your lists.

A table's page first says whether the table is up to date, whether it is right and who looks after it. The tabs hold the rest:

| Tab | What it shows |
| --- | --- |
| **Data** | The rows. You can look for a value and filter by column. |
| **Columns** | What each column holds, and how the columns changed. |
| **Where it comes from** | The tables it is built from and the tables built from it. |
| **History** | Each load, and each try that failed. You can go back to an earlier version. |
| **Checks** | What should always be true, and whether it is. |
| **Who can see it** | Whether some of it is hidden, and from whom. |

**Map** shows the tables around one table. Use it before you change something, to see who depends on it.

### Add it to an older project

If your project was made without Observatory, add both packages and let Phlo write the settings:

```bash
uv add phlo-api phlo-observatory
uv run phlo services init --observatory-dev
uv run phlo services start
```

## Who can do what

By default there is no sign-in. Only programs on your own machine can reach Observatory, and everyone who opens it is the user `dev_user`. That user can:

- read everything
- load data, and cancel or retry runs
- create and merge branches
- upload CSV files
- edit queries, notebooks and metrics

It cannot manage services, settings or other people's access.

The rules are in `.phlo/authorization/roles.yaml` and `policies.yaml`. Phlo writes these files once and does not overwrite your changes.

If you open Observatory to other machines with `--publish-all-interfaces`, anyone who can reach it is signed in as `dev_user`. Turn on sign-in first.

## Require sign-in

```bash
uv run phlo services init --auth
uv run phlo services start
```

Observatory, Dagster and the other web pages now ask for an email and password. Sign in as `admin@phlo.localhost`. This prints the password:

```bash
grep PHLO_SIGN_IN_PASSWORD .phlo/secrets/.env
```

You sign in once for all of them. You stay signed in as long as you visit at least once a week. The `phlo` command signs in by itself.

To use another email address, set it in `phlo.yaml` and run `phlo services init --auth` again:

```yaml
env:
  PHLO_SIGN_IN_EMAIL: you@example.com
```

Databases, Trino and Nessie are not web pages, so this sign-in does not cover them. They have their own generated passwords and are reachable only from your machine.

If your project already runs without sign-in, add it with the upgrade command. The first command saves a plan, shows what will change and prints a code. Put that code in place of `TOKEN`:

```bash
uv run phlo services upgrade --auth --output upgrade-plan.json
uv run phlo services upgrade --auth --apply upgrade-plan.json --confirm TOKEN
uv run phlo services start
```

This account is for one person on their own machine. For a team, connect your company's sign-in instead: see [Secure the stack](secure-the-stack.md).

## Query page

The Query page and the SQL cells in notebooks can read your data but never change it. They work without any setup.

With the default services, they use a separate copy of Trino called `trino-preview`, so a heavy query does not slow down your loads. A query stops after 20 seconds, or when it has read 256 MB. In a project that uses DuckDB, queries run on DuckDB instead.

To use a Trino server of your own for this, see `uv run phlo trino preview provision --help`. Then set `PHLO_V1_PREVIEW_TRINO_URL` under `env:` in `phlo.yaml`, and run `uv run phlo services remove trino-preview`.

## Show more than one environment

An environment is one running copy of your lakehouse, for example one for testing and one that people rely on. A new project has one, called `sandbox`. Observatory shows a menu to switch between them when `phlo.yaml` lists more:

```yaml
default_environment: sandbox
environments:
  sandbox:
    dagster_location: phlo_dagster.framework.definitions
    nessie_ref: main
    compose_project: my-project
```

| Setting | What to put there |
| --- | --- |
| `dagster_location` | The name of the code location in Dagster |
| `nessie_ref` | The catalog branch to read tables from |
| `compose_project` | The name of the project that runs the services |

Each environment needs its own value for all three. Names use lower case letters, digits, `_` and `-`.

Then run `phlo services init` again, restart the services, and add the new name to `.phlo/authorization/policies.yaml` wherever `env=sandbox` appears. Without that, nobody can open it.

If you copy finished tables from one environment to another, say which way they go:

```yaml
promotion:
  source_environment: sandbox
  target_environment: warehouse
```

## If something is missing

**The upload or SQL editor says a provider is missing.** The API image was built before you added the package. Build it again:

```bash
uv run phlo services init
uv run phlo services start --build
```

**The API says `migration-required` and does not start.** Its database is from an older version. This backs up the lakehouse, updates the database and starts the services again:

```bash
uv run phlo migrate database status
uv run phlo migrate database apply
```

**Observatory shows an environment as unavailable.** One of its services is down. Run `uv run phlo services status` to see which.

To check the settings without starting anything, run `uv run phlo services preflight --observatory-dev`.

## Related

- [Use notebooks](use-notebooks.md) to work with your tables in Python and SQL.
- [Secure the stack](secure-the-stack.md) for company sign-in and encrypted connections.
- [Observatory's upload and SQL editor in the API image](../contributing/observatory-api-image.md) if you build your own API image.
