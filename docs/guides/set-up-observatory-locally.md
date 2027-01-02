# Set up Observatory locally

Observatory is phlo's web interface. It shows your tables, runs and checks, and lets you query data and start loads. New projects already include it. This guide shows how to open it, add sign-in, and fix the usual problems.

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
| **Runs** | See what ran, why something failed, and the logs. Jobs and schedules are here too. |
| **Lakehouse** | See the services, add tools, make backups, and change passwords, settings and who has access. |

[Pages of Observatory](../reference/observatory-pages.md) says what every page is for.

Press `Ctrl+K` (`⌘K` on a Mac) to go straight to a table, a page or an action. To see two pages at once, hold `Alt` and click a link. The page opens [beside the one you are on](../reference/observatory-pages.md#open-pages-beside-each-other).

Lists of tables have a heading for each domain, such as Shop or Diabetes. Click a heading to hide its tables, and click it again to show them. phlo works out the domain of each table by itself, and [you can change it](govern-a-data-product.md#say-which-domain-a-table-is-in).

On most pages, what you pick in a list opens beside it. Use the arrow buttons there to go to the next one. On a phone you see one of the two at a time.

The row of small marks next to a table or a service shows how it did lately, the newest on the right. A tall red mark is a time it failed.

### Find a table

Open **Data**. Type part of a name, a column or a description, or choose a domain. Put the tables you use often in a list with **Add to a list**. Only you see your lists.

Pick a table to see it beside the list, and choose **Open** for its own page. It first says whether the table is up to date, whether it is right, which domain it is in and who looks after it. The tabs hold the rest:

| Tab | What it shows |
| --- | --- |
| **Data** | The rows. You can look for a value and filter by column. |
| **Columns** | What each column holds, and how the columns changed. |
| **Where it comes from** | The tables it is built from and the tables built from it. |
| **History** | Each load, and each try that failed. You can go back to an earlier version. |
| **Checks** | What should always be true, and whether it is. |
| **Who can see it** | Whether some of it is hidden, and from whom. |

**Map** shows the tables around one table. Use it before you change something, to see who depends on it.

### Change a model

Open **Models** to read a model's SQL, change it, see on a private copy which rows would change, and put it live. [Change a model from Observatory](change-a-model.md) shows the steps.

### Turn a file into a table

You need a CSV file and nothing else. In a new project, **Home** offers it. Later, open **Data → Sources** and choose **Upload a CSV**.

1. Pick the file. phlo reads it and works out what each column holds. It asks about what it cannot tell, such as whether `03/12/2026` is in March or December.
2. Load it. You get a table and can look at its rows.
3. Choose what must always be true, for example that every order has a country. phlo suggests checks from the rows it has.
4. Choose when phlo looks for new files. It reads all files in the folder each time, so a corrected file corrects the table.

If a row breaks a check, the load stops and the table keeps the rows it had. The page shows the row. Correct the file, load the other rows without it, or drop the check.

**Remove this table** takes the table away again, with every load of it. The files are kept in `inbox/taken-back`.

Everything is in your project, so you can also work without the page:

| Path | What it holds |
| --- | --- |
| `inbox/orders/` | The CSV files. Put new ones here. |
| `domains/files/ingest/orders.yml` | The columns, checks, owner and schedule. |

New projects leave `inbox/` out of version control, because it holds data. Commit the description, and [back up](back-up-and-restore.md) the files.

A file can have up to 10 MB. For more than that, or for data that comes from an API or a database, see [Write a load in Python](ingest-data.md).

### Add it to an older project

If your project was made without Observatory, add both packages and let phlo write the settings:

```bash
uv add phlo-api phlo-observatory
uv run phlo services init --observatory-dev
uv run phlo services start
```

## Who can do what

By default there is no sign-in. Only programs on your own machine can reach Observatory, and everyone who opens it is the user `dev_user`. That user is an administrator, and can do everything:

- read everything
- load data, and cancel or retry runs
- create and merge branches
- upload CSV files
- edit queries, notebooks and metrics
- change models, try them and put them live
- restart services, add tools and make backups
- change settings, passwords and who has access

The terminal is the one thing that stays off until you [turn it on](monitor-and-debug.md#open-a-terminal-in-the-browser).

The rules are in `access/roles.yaml` and `access/policies.yaml`. phlo writes these files once and does not overwrite your changes. [Change who may do what](../reference/auth-and-access.md#change-who-may-do-what) shows how to give someone less.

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

On a lake, Trino uses the same account, and everyone sees in Trino [what they see in Observatory](secure-the-stack.md#sign-in-for-the-query-engine). This sign-in does not cover PostgreSQL, MinIO and Nessie. Only your machine can reach them, and PostgreSQL and MinIO have generated passwords.

If your project already runs without sign-in, run `phlo services init --auth` with `--force`. Your account gets the rights of an administrator, and everyone to whom you gave a role keeps that role. In Observatory, **Lakehouse**, **People and access** runs the same commands:

```bash
uv run phlo services init --auth --force
uv run phlo services start
```

This account is for one person on their own machine. For a team, connect your company's sign-in instead: see [Secure the stack](secure-the-stack.md).

## Query page

On the Query page and in the SQL cells of notebooks you ask questions of your data, and you can [change tables](change-tables-with-sql.md) there too. Both work without any setup.

The list on the left shows every table under its domain. Open a table to see its columns, and choose a column to see what it holds. Pick a row of an answer to see all its values beside it, and the rows like it. An answer shows at most 1,000 rows. **Add to a notebook** keeps a query with its answer, and **Download** saves the answer as a CSV file.

With the default services, queries use a separate, read-only copy of Trino called `trino-preview`, so a heavy query does not slow down your loads. A query stops after 20 seconds, or when it has read 256 MB. In a project that uses DuckDB, queries run on DuckDB instead.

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
| `nessie_ref` | The catalogue branch to read tables from |
| `compose_project` | The name of the project that runs the services |

Each environment needs its own value for all three. Names use lower case letters, digits, `_` and `-`.

Then run `phlo services init` again, restart the services, and add the new name to `access/policies.yaml` wherever `env=sandbox` appears. Without that, nobody can open it.

If you copy finished tables from one environment to another, say which way they go:

```yaml
promotion:
  source_environment: sandbox
  target_environment: warehouse
```

## If something is missing

**The upload or SQL editor says a package is missing.** The API image was built before you added the package. Build it again:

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
