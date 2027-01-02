# Configuration

Every key you can put in `phlo.yaml`, and the files phlo reads settings from. All of it is optional: a project made by `phlo init` works as it is.

After you change `phlo.yaml` in a project with services, run `uv run phlo services init` and then `uv run phlo services start`. A project without services reads the file each time you run a command.

## Change a setting

You can edit `phlo.yaml` by hand. For the settings people change most, there is a page in Observatory, **Settings**, and a command:

```bash
uv run phlo settings list
uv run phlo settings set wap.enabled=true --check
uv run phlo settings set wap.enabled=true
```

`--check` says what would restart. Without it, phlo writes the new value, keeps your comments, and restarts only the services that need it. If one does not start, the old settings come back. `phlo settings set wap.enabled=` goes back to the default.

An administrator can also use SQL, on the Query page or in a notebook:

```sql
SHOW SETTINGS;
ALTER LAKEHOUSE SET timezone = 'Europe/London', changes.review = 'required';
ALTER LAKEHOUSE UNSET timezone;
```

Write text between single quotes, and `TRUE` or `FALSE` for a switch. It needs the helper on the lakehouse's computer, which starts with the services.

These say how much runs at once:

| Setting | Default | On |
| --- | --- | --- |
| `env.PHLO_DAGSTER_MAX_RUNS` | `10` runs | Dagster |
| `env.PHLO_DBOS_MAX_LAUNCHES` | `4` runs | DBOS |
| `env.PHLO_DBOS_MAX_CONCURRENCY` | `8` tables in one run | DBOS |

Raise them if runs wait. Each run needs memory.

## Split phlo.yaml

One file is enough for most projects. When it gets long, `phlo.yaml` can include others:

```yaml
name: shop
include:
  - config/alerts.yaml
  - config/services/*.yaml
```

Each file has the same keys as `phlo.yaml`, with nothing around them. This is `config/alerts.yaml`:

```yaml
alerts:
  to: ${SLACK_WEBHOOK_URL}
  events: [run_failed, check_failed]
```

- Paths are inside the project and start at the folder of `phlo.yaml`. A link that leads out of the project is an error. `*` and `?` stand for any part of a name, and `**/` for any folders.
- **A setting can be in one file only.** phlo stops and names both files if it finds one twice. Parts of a block, such as two entries of `services`, can be in different files.
- An entry that finds no file is an error, so a wrong name does not go unnoticed. So is the same name twice in one block.
- Only `phlo.yaml` can include files, and `format_version` stays there.

`phlo settings set`, `phlo services add` and Observatory change a setting in the file that has it. New settings go to the file with the block they belong to, or else to `phlo.yaml`.

Files in `access/tables/` need no `include`. They hold only the rules about [who sees what](access-policies.md). `phlo.toml` can be split in the same way: see [Transform with phlo-transform](../guides/transform-with-phlo-transform.md#split-phlotoml).

## Find the key you need

| To do this | Use | Guide |
| --- | --- | --- |
| Choose when a day starts, and whose clock schedules go by | [`timezone`](#project) | [Partitions and schedules](../concepts/assets-partitions-and-schedules.md#time-zone) |
| Set an environment variable for phlo | [`env`](#env) | |
| Choose which package does a job, such as running queries | [`capabilities`](#capabilities) | |
| Change a service: its port, memory or image | [`services`](#services) | |
| Change a file that phlo generates for a service | `infrastructure.services.<name>.files` | [Change generated files](change-generated-files.md) |
| Run services with Podman, or without containers | [`infrastructure`](#infrastructure) | [Choose your stack](../guides/choose-your-stack.md) |
| Hold new data back until its checks pass | [`wap`](#wap) | [Write, audit, publish](write-audit-publish.md) |
| Ask for a second person before a model changes | [`changes`](#changes) | [Change a model](../guides/change-a-model.md) |
| Be told when something fails | [`alerts`](#alerts) | [Send alerts](../guides/send-alerts.md) |
| Keep backups somewhere else, or on a schedule | [`backup`](#backup) | [Back up and restore](../guides/back-up-and-restore.md) |
| Delete old rows | [`retention`](#retention) | [Delete old data](../guides/retain-data.md) |
| Send files to someone else | [`exports`](#exports) | [Export and send files](../guides/export-files.md) |
| Read from or write to a warehouse | [`connections`](#connections) | [Connect warehouses](../guides/connect-warehouses.md) |
| Let BI tools read the tables | [`connect`](#connect) | [Connect tools](../guides/connect-tools.md) |
| Keep the tables in your own bucket | [`object_store`](#object_store) | [Keep tables in your bucket](../guides/keep-tables-in-your-bucket.md) |
| Keep passwords in a secret manager | [`secrets`](#secrets) | [Manage secrets](../guides/manage-secrets.md) |
| Encrypt traffic between services | [`tls`](#tls) | [Secure the stack](../guides/secure-the-stack.md) |
| Make people sign in to run queries | [`query_auth`](#query_auth) | [Secure the stack](../guides/secure-the-stack.md) |
| Hide columns, rows or tables from some people | `access_policies` | [Limit who sees what](access-policies.md) |
| Say what is in a column, and hide it in every table | `labels` | [Hide everything with a label](access-policies.md#hide-everything-with-a-label) |
| Keep phlo from suggesting to hide a column | `not_personal_data` | [Find personal data](access-policies.md#find-personal-data) |
| Decide who may use the API and Observatory | [`authentication`](#authentication), [`api`](#api) | [Sign-in and permissions](auth-and-access.md) |
| Stop long queries, or record every query | `trino` | [Trino limits and query log](trino-settings.md) |
| Let a language model write SQL and drafts in Observatory | [`assistant`](#assistant) | [Flo](../guides/ask-flo.md) |
| Let SQL sort and read texts with that model | [`assistant`](#assistant) | [Sort and read texts with SQL](../guides/ask-a-model-in-sql.md) |
| Choose what agents may do without a person | [`agents`](#agents) | [Let an agent work](../guides/let-agents-ask.md) |
| Let notebooks reach the network | [`notebooks`](#notebooks) | [Use notebooks](../guides/use-notebooks.md) |
| Open a terminal from Observatory | [`terminal`](#terminal) | [Monitor and debug](../guides/monitor-and-debug.md#open-a-terminal-in-the-browser) |
| Give your own pipelines settings | [`settings`](#settings) | |
| Name several environments, such as staging and production | [`environments`](#environments) | |

## Project

| Key | Default | Meaning |
| --- | --- | --- |
| `name` | none | The project's name. It is part of the container names. |
| `description` | none | A sentence for people. |
| `timezone` | `UTC` | The [time zone](../concepts/assets-partitions-and-schedules.md#time-zone) of the project, such as `Europe/London`. A day of data starts at midnight there, and schedules go by its clock. Backups are the exception: they go by the clock of this computer. |
| `format_version` | `1` | The format of this file. `uv run phlo migrate config --write` moves an older file to the current format. |
| `regulated` | `false` | Turns on regulated mode, which records more and refuses more. See [Sign-in and permissions](auth-and-access.md#regulated-mode). |
| `helper` | `true` | Runs a small helper on this computer that lets Observatory restart and change services. With `false`, Observatory shows you the command instead. |
| `names` | `true` | Lets you open Observatory and the tools of a puddle by name, such as `http://observatory.phlo.localhost`. With `false`, only the ports work. It needs the helper, and does nothing on a pond or lake. |

### `env`

Environment variables for phlo, as names and values:

```yaml
env:
  PHLO_LOG_LEVEL: INFO
```

They apply to the commands you type. `phlo services init` also copies them to the generated files. To set a variable inside a container, use `services.<name>.environment`. Never put a password here: `uv run phlo secrets set NAME` keeps it out of Git.

[All settings](settings.md) lists the variables that exist.

### `capabilities`

A *capability* is a job that a package can do, such as storing tables. When two installed packages can do the same job, `defaults` says which one does it:

```yaml
capabilities:
  defaults:
    table_store: ducklake
    query_engine: duckdb
```

`phlo init` writes this for the stack you chose. See [Packages and capabilities](../concepts/plugins-and-capabilities.md).

### `settings`

Settings of your own, for your pipeline code to read:

| Key | Who gets it |
| --- | --- |
| `settings` | Every pipeline. |
| `settings.<name>` | Pipelines that ask for the name `<name>`. It wins over `settings`. |

An environment variable called `PHLO_SETTINGS__<SETTING>` or `PHLO_SETTINGS__<NAME>__<SETTING>` wins over `phlo.yaml`. The project's own environment files and secrets can also use the plain name of the setting. A shell cannot, because it has names such as `PATH` and `USER` of its own.

## Services

### `services`

One block for each service, by name:

```yaml
services:
  trino:
    memory: 6g
  superset:
    enabled: false
```

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | Whether the service is part of the project. |
| `ports` | the package's | Ports, such as `"8080:3000"`. The list replaces the package's list. |
| `environment` | none | Environment variables. They are added to the package's. |
| `volumes` | none | Folders to mount. They are added to the package's. |
| `extra_hosts` | none | Extra host names, as `name:address`. |
| `depends_on` | the package's | Services that must start first. The list replaces the package's list. |
| `command` | the package's | The command that the container runs. |
| `memory` | the package's | Memory limit, such as `4g`. `unlimited` removes the limit. |
| `logging` | `infrastructure.logging` | [Log rotation](#infrastructure) for this service only. |
| `files` | none | [Change generated files](change-generated-files.md). |
| `authorization` | none | For `phlo-api` only. It wins over [`api.authorization`](#api). |
| `type` | `installed` | `inline` adds a container of your own, which needs `image` or `build`. |
| `image`, `build`, `healthcheck` | none | For an `inline` service, written as in Docker Compose. |

Raise a service's memory when Docker says that it ran out. This prints `true` if it did:

```bash
docker inspect <container> --format '{{.State.OOMKilled}}'
```

### `infrastructure`

| Key | Default | Meaning |
| --- | --- | --- |
| `container_backend` | `docker` | What runs the services: `docker`, `podman`, `auto`, or `none` to run them as ordinary programs on this computer. `phlo init --stack puddle` sets `none`. |
| `logging` | `true` | Keeps container logs small: at most 3 files of 10 MB each. Set `max_size` and `max_files` to change that, or `false` to leave logs to Docker. |
| `memory_limits` | `true` | Uses the memory limit that each package declares. `false` removes them all. A limit you set in `services` still counts. |
| `record_service_events` | `true` | Records when containers stop or restart, so that `phlo logs` and `phlo why` can tell you. |
| `services` | none | The same keys as [`services`](#services), for services that a package brings. A key that stands in both places counts from here. |

```yaml
infrastructure:
  logging:
    max_size: 50m
    max_files: 5
```

Podman keeps one log file for each container, so only `max_size` applies there.

### `object_store`

A bucket of your own instead of the object store that the stack runs.

| Key | Default | Meaning |
| --- | --- | --- |
| `provider` | required | The package that talks to it, such as `s3`. |
| `location` | required | Where to keep the data, such as `s3://acme-lake/phlo`. |
| other keys | | The provider's own settings. |

`phlo init --object-store <url>` writes this for you.

### `secrets`

| Key | Default | Meaning |
| --- | --- | --- |
| `provider` | required | The secret manager that holds the passwords, such as `openbao`. |
| other keys | | The provider's own settings. |

Without this block, passwords stay in the project. `uv run phlo secrets use openbao` moves them and writes the block.

## Running pipelines

### `schedules`

What runs by itself, and what phlo does when a run was missed. It works the same on Dagster, Airflow and DBOS. On a puddle, `uv run phlo worker` or a running `dbos-worker` service starts the runs.

```yaml
schedules:
  cron: 0 6 * * *
  tidy: 0 4 * * 0
```

| Key | Default | Meaning |
| --- | --- | --- |
| `cron` | none | When every load, model and export runs that has no `cron` of its own, each after what it reads. Without it, only assets with a `cron` run by themselves. `cron="never"` on an asset keeps it out. To stop an asset completely, [turn it off](../concepts/assets-partitions-and-schedules.md#turn-an-asset-off). |
| `catch_up_days` | `7` | How many days back a scheduled run looks for days that were missed, to load them too, also after you paused a schedule. `0` loads only the latest day. |
| `late_after_hours` | `2` | How long after its scheduled time a table counts as late. A table with `freshness_hours` goes by those. `phlo status --stale` uses the same limits. |
| `heartbeat` | none | A web address that phlo requests every 5 minutes while schedules run. An outside service then tells you when the requests stop. |
| `tidy` | none | When to [tidy every table](../guides/maintain-a-table.md#tidy-on-a-schedule). phlo does this [itself](../guides/upkeep.md), on every orchestrator. To keep old versions for longer than 7 days, write `{cron: 0 4 * * 0, keep_days: 30}`. |

Times are in the project's `timezone`.

### `wap`

*Write, audit, publish*: new data goes to a private copy that nobody reads, and goes live once its checks pass.

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `false` | Every materialise and backfill goes through a branch first. |
| `require_approval` | `false` | A person must approve each run before it goes live. Needs `enabled`. |
| `require_candidate_bound_checks` | `false` | The run goes live only if the checks ran on exactly the data that is waiting. Needs the `branch` strategy. |
| `strategy` | `branch` | `branch` uses Nessie branches. `snapshot` is for catalogues without branches, such as Polaris. |
| `job_name` | `__ASSET_JOB` | The Dagster job that is launched. |
| `repository_location_name` | the orchestrator's own | The code location to launch in. |
| `repository_name` | `__repository__` | The Dagster repository. |
| `dagster_url` | none | A Dagster server elsewhere. It must end in `/graphql`, and use HTTPS unless it is on this computer. |

### `changes`

What happens to a model that someone edits in Observatory.

| Key | Default | Meaning |
| --- | --- | --- |
| `review` | `optional` | `required` lets a change go live only after someone else approved it. |
| `commit` | `false` | Commits the changed files to Git when they go live. |

### `alerts`

One place, or a list of them, is enough:

```yaml
alerts: [observatory, "${SLACK_WEBHOOK_URL}"]
```

| Key | Default | Meaning |
| --- | --- | --- |
| `to` | required | Where alerts go: one place or a list. `observatory` shows them [behind the bell](../guides/send-alerts.md#in-observatory) in Observatory. Anything else is a URL. |
| `events` | all | Which events to send: `run_failed`, `check_failed`, `load_unusual`, `approval_waiting`, `problem_reported`, `backup_failed`, `upkeep_failed`, `service_unhealthy` and `computer_low`. The last two also tell you when all is well again. |
| `ignore_unusual_loads` | none | Assets whose loads may have [any size](../guides/send-alerts.md#loads-of-an-unusual-size). `*` stands for any text. |

`${NAME}` is read from the project's secrets. Set it with `uv run phlo secrets set NAME`.

### `notebooks`

| Key | Default | Meaning |
| --- | --- | --- |
| `kernel_network` | `sealed` | What notebook code can reach: `sealed` is nothing, `lakehouse` is the stack's own services, and `open` is the internet too. |

### `environments`

The environments that Observatory can show and that you can move tested code between.

| Key | Default | Meaning |
| --- | --- | --- |
| `environments.<name>.dagster_location` | required | The Dagster code location of this environment. |
| `environments.<name>.nessie_ref` | required | Its Nessie branch. |
| `environments.<name>.compose_project` | none | Its Docker Compose project. |
| `environments.<name>.service_health_urls` | none | Service names and the addresses that say whether they are well. |
| `environments.<name>.preview` | none | `catalog`, `catalog_file` and `password_file`, to let people query it read-only. |
| `default_environment` | none | The one that Observatory opens with. |
| `promotion` | none | `source_environment` and `target_environment`. See [Put tested code live from staging](staging-promotions.md). |

Two environments cannot share a code location, a branch or a Compose project.

## Data that leaves or gets deleted

### `exports`

`exports.destinations` gives each place that you send files to a name. A name has lower-case letters, digits, `_` and `-`.

```yaml
exports:
  destinations:
    client:
      to: sftp://phlo@files.example.com/incoming
      password: ${CLIENT_SFTP_PASSWORD}
```

| Key | Default | Meaning |
| --- | --- | --- |
| `to` | required | The address: `s3://`, `sftp://`, `postgresql://`, `clickhouse://` or `file:///`. |
| `layout` | `runs` | For files: `runs` keeps a folder for every run, `latest` keeps one folder and replaces it. |
| other keys | | The destination's own settings, such as `schema`, `tables`, `mode` and passwords. |

`exports.tables` exports a table without any code. Each name becomes an asset. `orders_file: gold.orders` is enough to write a CSV file. The longer form has these keys:

| Key | Default | Meaning |
| --- | --- | --- |
| `table` | required | The table, as `schema.table`. |
| `columns` | all | The columns to export, in this order. |
| `to` | none | One of the destinations above, or a list of them. `postgres` is the project's own PostgreSQL and needs no entry above. |
| `file` | the table's name | The file name, ending in `.csv` or `.parquet`. |
| `cron` | [`schedules.cron`](#schedules) | A schedule for this export alone, or `never`. |

[Export and send files](../guides/export-files.md#export-a-table) shows both forms.

### `connections`

Databases outside the stack, each under a name of your choice. A name cannot start with `phlo_`.

| Key | Default | Meaning |
| --- | --- | --- |
| `type` | required | The kind of database: `snowflake`, `bigquery`, `databricks` and others. |
| `sling` | none | Extra options passed to Sling as they are. |
| other keys | | The settings of that kind of database. |

### `connect`

How programs outside the stack reach it. `uv run phlo connect` prints the addresses and writes these keys.

| Key | Default | Meaning |
| --- | --- | --- |
| `reader` | `false` | Makes a user, `phlo-reader`, that can only read. Needs [`query_auth`](#query_auth). |
| `catalog` | `false` | Runs a read-only Iceberg catalogue for query engines outside the stack. |
| `host` | `localhost` | The host name that those programs should use. |

### `upkeep`

When phlo does [small jobs of its own](../guides/upkeep.md). `uv run phlo upkeep set` writes these keys. The time for backups is [`backup.schedule`](#backup), and the time for tidying tables is [`schedules.tidy`](#schedules).

| Key | Default | Meaning |
| --- | --- | --- |
| `updates` | `0 7 * * *` | When to look for a newer phlo, as a five-field cron expression in the project's `timezone`. `never` turns it off. |
| `old_data` | `17 3 * * *` | When to delete rows that are older than their table's [`retention`](../guides/retain-data.md) says. A table without it keeps all of its rows. `never` turns it off. |

### `backup`

| Key | Default | Meaning |
| --- | --- | --- |
| `schedule` | none | When to back up, as a five-field cron expression in the project's `timezone`. phlo's helper makes the backup. `uv run phlo backup schedule enable` sets it. |
| `online` | `false` | Backs up without stopping the services that allow it. |
| `pitr` | `false` | Keeps PostgreSQL's log of changes, so that you can restore to a moment in time. |
| `retention` | none | Which backups to keep. Without it, none is ever deleted. |
| `remote` | none | A bucket to copy backups to. |

`backup.retention` needs `keep_last` or `keep_days`. A backup is kept if either of them says so.

| Key | Default | Meaning |
| --- | --- | --- |
| `keep_last` | none | Keep this many of the newest backups. |
| `keep_days` | none | Keep every backup younger than this many days. |
| `remote` | `false` | Also delete from the bucket. A locked backup stays until its lock ends. |

`backup.remote` is any bucket that speaks S3:

| Key | Default | Meaning |
| --- | --- | --- |
| `endpoint` | required | The address of the storage service. Without `http://` it uses TLS. |
| `bucket` | required | The bucket. It is created if it does not exist. |
| `region` | none | The bucket's region. |
| `prefix` | `phlo-backups` | The folder inside the bucket. |
| `encryption` | none | `sse-s3`, or a `mode` of `sse-kms` with a `key_id`, which needs HTTPS. |
| `object_lock` | none | `days` (1 to 36500) during which nobody can delete a backup. `mode` is `governance` or `compliance`. |

The bucket's keys never go in `phlo.yaml`. Store them as the secrets `BACKUP_REMOTE_ACCESS_KEY` and `BACKUP_REMOTE_SECRET_KEY`. `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` work too. Add `_FILE` to the first two names to point at files that hold the keys.

### `retention`

Deletes old rows from tables that phlo did not create. For a table that phlo loads, use the `retention` argument of its loader instead.

```yaml
retention:
  raw.access_log:
    column: happened_at
    keep: 400d
```

| Key | Default | Meaning |
| --- | --- | --- |
| `column` | required | The date or time that says how old a row is. |
| `keep` | required | Rows older than this are deleted. |
| `snapshots` | none | Also deletes old versions of the table. At least `7d`. |

## Who may do what

### `authentication`

| Key | Default | Meaning |
| --- | --- | --- |
| `provider` | none | How the API learns who is asking: `jwt`, `proxy`, `static` or `service_token`. |
| other keys | | That provider's settings. |

### `api`

| Key | Default | Meaning |
| --- | --- | --- |
| `authorization.backend` | none | What decides who may do what. `default` reads the roles and rules in `access/`. |
| `authorization.mode` | `optional`, or `required` in production | With `required`, the API answers nobody until a backend is set. |
| `audit` | `false` | Records every refusal and every change in a log that shows tampering. |
| `second_factor` | `false` | Asks for a second sign-in step before someone gives access, merges a branch, goes back to an older table or loads one in full. It needs a sign-in service that asks for a code. Regulated mode always asks. |

### `terminal`

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `false` | Lets administrators open a shell on this computer from Observatory. It is the shell of the person who started phlo. Observatory can turn it off, and can turn it on only while no other computer can open it. Anywhere else, use `uv run phlo settings set terminal.enabled=true`. It needs macOS or Linux, and the helper. |

### `agents`

What an agent may do without a person, when it asks over MCP or the API. [Let an agent work](../guides/let-agents-ask.md) says how requests work, and Observatory lists every action.

| Key | Default | Meaning |
| --- | --- | --- |
| `actions` | `{}` | What happens when an agent asks for an action, set by the action's name: `auto` runs it at once, `ask` waits until a person approves it in Observatory, and `never` refuses it. Any action that you do not list is `ask`. Actions that change access, passwords, settings or files, run a command or need a signature always wait for a person. |

```yaml
agents:
  actions:
    asset_run: auto
    branch_delete: never
```

### `assistant`

The language models that help in Observatory and [read texts in SQL](../guides/ask-a-model-in-sql.md). They are off until you turn them on. [The guide to Flo](../guides/ask-flo.md), the AI helper, has the steps, and says what the model sees.

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `false` | Turns on the drafts of descriptions, SQL, models and metrics, and Flo's chat, when a hosted model is there for it. |
| `provider` | `own` | Who writes SQL and drafts: `own` for a server that speaks OpenAI's chat completions, such as Ollama, `openai`, `anthropic`, or one that another package adds. |
| `address` | none | Where your own server is, as the computer that runs phlo opens it, such as `http://localhost:11434/v1`. A hosted provider needs none. |
| `model` | none | The model that writes SQL and drafts. |
| `chat_provider` | `provider`, when it is hosted | Who answers in the chat: a hosted provider, such as `openai` or `anthropic`. Without one, a server of your own gives you no chat. |
| `chat_model` | same as `model` | The model that answers in the chat. Needed when `chat_provider` is not the same as `provider`. |
| `show_rows` | `false` | Lets the model see rows that the person asking may read. Hidden columns stay hidden. |
| `show_files` | `true` | Lets the chat read the project's code and settings files, for someone who may change the project. Files that can hold secrets stay closed. What is in data files also needs `show_rows`. |
| `search_web` | `true` | Lets the chat search the web and read pages there, with the search of its own `chat_provider`. After the chat saw rows, errors or logs, a person approves each search. |
| `send_texts` | `false` | Lets the [`ai_` functions in SQL](../guides/ask-a-model-in-sql.md) send texts from your rows to a hosted `provider`, or to an `address` on the internet. A server on this computer or its own network gets them without this. |
| `most_texts` | `1000` | The most new texts that one query or model may ask about with the `ai_` functions, up to 30,000. With more, it is refused before anything is asked. |
| `show_errors` | `false` | Lets the model see the error of a failed run or query. |
| `show_logs` | `false` | Lets the model see the last lines of a failed run's log. |
| `monthly_limit` | `0` | The most tokens a month, read and written together. `0` means no limit. |
| `keep_days` | `90` | Days that phlo keeps chats and the record of what the model was sent. An answer of an `ai_` function goes when nothing has used it for as long. |

The key of `provider` is the project secret `PHLO_ASSISTANT_KEY`: `uv run phlo secrets set PHLO_ASSISTANT_KEY`. A different `chat_provider` has its own, `PHLO_ASSISTANT_CHAT_KEY`. Each key goes only to the provider that it is for. phlo reads `assistant` again for each question, so nothing restarts when you change it.

### `tls`

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `false` | Encrypts traffic to PostgreSQL, MinIO, Nessie and Trino, with certificates that phlo makes in `.phlo/certs`. `uv run phlo services init --tls` sets it. |

### `query_auth`

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `false` | Trino accepts only known users, each with a password. Needs `tls`. `uv run phlo services init --auth` and `--query-auth` set both. |
| `users` | none | More users, for a BI tool for example. Each has a `user`, an `access` of `read` or `write`, and optionally the name of the secret that holds its `password`. |
| `identity_provider.enabled` | on if people sign in to the web pages | People sign in to Trino with the same account. Their role in `access/roles.yaml` says what they may see. |
| `identity_provider.principal` | `email` | The part of the sign-in token that names the person. |
| `identity_provider.discovery` | `false` with the sign-in service that phlo brings, otherwise `true` | Reads the sign-in service's addresses from the service itself. |

A user's password is made for you. The secret is called `QUERY_USER_<USER>_PASSWORD` unless you name another, and `uv run phlo secrets get` prints it.

## Where settings come from

Besides `phlo.yaml`, phlo reads environment variables. The same variable can be set in several places. The highest one in this list wins:

1. The shell that you type the command in.
2. The project's secrets: `.phlo/secrets/.env`, or `.phlo/secrets.sops.env` once you ran `phlo secrets encrypt`.
3. `.phlo/overrides/.env`, for settings of this computer only.
4. `.phlo/.env.local` and then `.phlo/.env`, in projects made by older versions.
5. The `env` block of `phlo.yaml`.
6. The default in the code.

Upper and lower case make no difference in a variable's name. A name that phlo does not know is ignored. [All settings](settings.md) lists every variable with its default.

## Tenant scope

A *tenant* is a customer or a department whose data others must not see. The API passes the tenant of a request to the authorisation backend, which decides with it.

A tenant is only that. It does not change the Docker Compose project, the schema that tables are in, or the Nessie branch.
