# Run a puddle or a pond

A puddle and a pond are the two smaller [stacks](choose-your-stack.md#pick-a-stack). A puddle is for one person on one machine and needs no Docker. A pond is for a small team that shares one machine, and runs five services in Docker.

Both keep tables in DuckLake: the rows are Parquet files, and a small database, the catalogue, lists which files belong to which table. DuckDB runs the queries.

> Phlo 0.20 does not have these stacks yet. Until the next release, [install the newest version](../getting-started/install.md#use-the-newest-version-before-it-is-released).

## Start a puddle

1. Create the project and install its packages:

   ```bash
   uvx --python 3.14 --from "phlo[defaults]" phlo init notes --stack puddle --template csv-batch
   cd notes
   uv sync
   ```

2. Load the example data for one day:

   ```bash
   uv run phlo run dlt_events --partition 2025-01-15
   ```

3. Look at it:

   ```bash
   uv run phlo duckdb query "select * from raw.events limit 10"
   ```

There are no services to start. The first load may take a little longer, because Phlo downloads the program that builds SQL models (about 100 MB).

If some of your loads have a schedule, keep this command running. Schedules only run while it does:

```bash
uv run phlo worker
```

To have the loads run while your computer is off, give the puddle [a small machine of its own](run-a-puddle-on-fly.md) that sleeps between them.

## Add Observatory to a puddle

Observatory is Phlo's web page. It shows your tables and runs, starts loads, and has a page to write queries in. A new puddle does not have it. This adds it, without Docker:

```bash
uv run phlo services add observatory
```

After about half a minute, open [localhost:3001](http://localhost:3001). Only this machine can open the page, and there is no sign-in. To let colleagues in, [share it through Tailscale](share-a-puddle.md).

The command starts four programs: the web page, the API behind it, a PostgreSQL database and `phlo worker`. The worker runs your schedules, so you do not have to start it yourself any more. The programs stop when you restart the machine. These commands stop them, start them, and show whether they run:

```bash
uv run phlo services stop
uv run phlo services start
uv run phlo services status
```

If you want only the API, for example to [connect a coding agent](../getting-started/coding-agents.md), add `phlo-api` instead of `observatory`.

### Open it by name

You can also open Observatory at [observatory.phlo.localhost](http://observatory.phlo.localhost). Each tool with a web page has such a name, for example `http://clickstack.phlo.localhost`. You do not have to set anything up. This command lists the names and ports:

```bash
uv run phlo services ports
```

- Type the `http://` the first time, or your browser may search for the name.
- Chrome, Edge and Firefox know these names. On some versions of macOS, Safari does not. If a name does not open, use the port number instead.
- Web addresses use port 80 unless they say otherwise. If another program on your computer uses port 80, or you are not allowed to use it, the names include a port too: `http://observatory.phlo.localhost:8880`.
- If you run several projects, the one that started first has the short names. The names for the other projects include the project name, such as `http://observatory.shop.phlo.localhost`.
- The names work only on this computer.

To turn the names off, set `names: false` in `phlo.yaml`.

### Take it out

To take Observatory out again, run `uv run phlo services remove observatory`. Your tables and runs stay.

| If | Then |
| --- | --- |
| Another program uses the port | Set `OBSERVATORY_PORT`, `PHLO_API_PORT` or `POSTGRES_PORT` under `env:` in `phlo.yaml`, then start again |
| Something does not start | Read its log: `uv run phlo services logs phlo-api` |
| You made the puddle with Phlo 0.20 or older | First put `container_backend: none` under `infrastructure:` in `phlo.yaml` |

Observatory keeps its own records, such as incidents and settings, in `.phlo/postgres/`. The states of your [data products](govern-a-data-product.md) and the snapshots of `phlo contracts` are in `.phlo/state/records.sqlite`, with or without Observatory. They stay in this project. If you move to another stack, they do not move with you.

## Add notebooks or another tool to a puddle

Some tools only run in a container. A puddle can have those too. Only the tool runs in Docker, and the rest of the puddle keeps running without it. Start Docker, then add the tool:

```bash
uv run phlo services add notebooks
```

`phlo services stop`, `start`, `status` and `logs` include the tool, and a backup holds its data. If Docker is not running, the rest of the puddle still starts. The command then ends with an error that says what the tool needs.

When you remove the last tool of this kind, its container goes and the puddle needs no Docker again. [Add or remove a tool](add-a-tool.md#on-a-puddle) says which tools work on a puddle.

## Start a pond

1. Start Docker, then create the project:

   ```bash
   uvx --python 3.14 --from "phlo[defaults]" phlo init shop --stack pond --template csv-batch
   cd shop
   uv sync
   ```

2. Start the services:

   ```bash
   uv run phlo services init
   uv run phlo services start
   ```

3. Load the example data for one day:

   ```bash
   uv run phlo run dlt_events --partition 2025-01-15
   ```

4. Open Observatory, Phlo's web page, at [localhost:3001](http://localhost:3001) to see the table and the run.

The five services are PostgreSQL (the catalogue), SeaweedFS (the files), the worker (runs loads and schedules), the API and Observatory. Schedules run in the worker, so there is no extra command to keep open.

Several people can read and write at once. Two runs never write the same table at the same time.

SeaweedFS support is a preview.

## Build SQL models

Put each model in the `transform/` folder of its domain as a `.sql` file, for example `domains/names/transform/gold/by_name.sql`. Then build it, together with everything it reads from:

```bash
uv run phlo run "+by_name"
```

[Transform with Phlo Transform](transform-with-phlo-transform.md) explains how to write them. If you created the project with `--transform dbt`, follow [Transform with dbt](transform-with-dbt.md) instead.

## Query your tables

```bash
uv run phlo tables list
uv run phlo tables history raw.events
uv run phlo duckdb query "select * from raw.events limit 10"
```

You can also use the Query page in Observatory, and on a pond also notebooks. Both can [change tables](change-tables-with-sql.md) too.

To open the tables from Power BI, Tableau, Metabase, DBeaver or another tool, run `uv run phlo connect`. It lists what can connect and prints the steps. These tools read the lake's files themselves, so Phlo's roles and hidden columns do not apply to them. [Connect tools](connect-tools.md) explains more.

## Use Dagster instead of DBOS

Both stacks use [DBOS](run-phlo-on-dbos.md) to run loads and schedules. To use Dagster, create the project with `--orchestrator dagster`. A puddle then needs Docker too: run `phlo services init` and `phlo services start` before the first load.

## Keep the data in a bucket

You can keep the Parquet files in a bucket. The bucket can be on Cloudflare R2, Amazon S3, or any storage that works like S3. The catalogue does not move. The tables keep their history.

For Cloudflare R2:

1. In the [Cloudflare dashboard](https://dash.cloudflare.com/?to=/:account/r2/overview), create a bucket. The bucket's settings show its address under **S3 API**.
2. Select **Manage API tokens**. Create a token with **Object Read & Write** for that bucket. Cloudflare shows the access key ID and the secret access key only once.
3. Run this command. It asks for the bucket's address and the two keys:

   ```bash
   uv run phlo storage use r2
   ```

For Amazon S3, you need an access key. The key must be allowed to list, read, write and delete files in the bucket. Then run:

```bash
uv run phlo storage use s3 --address s3://my-bucket --region eu-west-2
```

For another service that works like S3, use the same command. Add the service's address with `--endpoint https://storage.example.com`.

You can also do this in Observatory. Open **Lakehouse**, then **Storage**, and select **Move the files**.

This is what happens during the move:

1. Phlo tests the bucket and the keys.
2. Phlo copies the files you already have. Everything keeps running.
3. Phlo stops the services that write tables.
4. Phlo copies the files that are new since step 2.
5. Phlo reads every table from the bucket.
6. Phlo starts the services again with the new settings.

If something fails, the tables stay where they were. You can run the command again. It only copies the files that are missing in the bucket.

- `--check` tests the bucket and moves nothing.
- `--folder NAME` chooses the folder in the bucket. Without it, the folder has the project's name.
- Phlo does not delete the old files. Delete them yourself when you no longer want them.
- `phlo backup` does not copy the files in a bucket. To protect them, turn on versioning or replication for the bucket.

To bring the files back into the project:

```bash
uv run phlo storage use here
```

[DuckLake details](../reference/ducklake-details.md#bucket-settings) lists the settings that these commands write. It also explains how to use your machine's AWS sign-in instead of keys.

## Keep the catalogue in MotherDuck

The catalogue lists the tables, and which files belong to them. You can keep it in [MotherDuck](https://motherduck.com), a hosted service for DuckDB. Other computers and people can then open the same tables, and you can query them on MotherDuck's website. Phlo still uses the DuckDB on your machine to load and query data.

First, keep the data in a bucket, as described above. MotherDuck cannot reach files on your machine. Then:

1. In MotherDuck, open [the access tokens](https://app.motherduck.com/settings/tokens) and create a token of the type **Read/Write**.
2. Run this command. It asks for the token:

   ```bash
   uv run phlo storage use motherduck
   ```

You can also do this in Observatory. Open **Lakehouse**, then **Storage**, and select **Use MotherDuck**.

This is what happens during the move:

1. Phlo tests the token.
2. Phlo stops the services that write tables.
3. Phlo copies the catalogue to a new database in MotherDuck.
4. Phlo reads every table through that database.
5. Phlo starts the services again.

The tables keep their history. If something fails, the tables keep using the old catalogue.

- Copies that `phlo try` made cannot move. If there are any, Phlo asks you to delete them first with `phlo try discard --all`.
- `--check` tests the token and moves nothing.
- `--database NAME` chooses the database's name in MotherDuck. Without it, the database has the project's name.
- `--keep-keys` does not give the bucket's keys to MotherDuck. Phlo works as usual, but MotherDuck cannot read the tables itself.

A token opens every database in its MotherDuck account. Phlo keeps the token with the project's secrets. When you make a new token, or new keys for the bucket, run the command again.

After the move, every load and query asks MotherDuck where the files are. So your machine needs the internet, and everything takes longer. In our test with small tables, a query took 5 to 8 seconds longer. A run of 12 tables took 90 to 150 seconds instead of 20. The extra time grows with the number of tables, not with their size. `phlo backup` does not copy a catalogue in MotherDuck.

To bring the catalogue back into the project:

```bash
uv run phlo storage use motherduck --back
```

Phlo then removes the bucket's keys from MotherDuck, and the token from the project. The database stays in MotherDuck, and nothing uses it. Delete it there when you no longer want it. Your project still uses the files that this database lists, so do not delete those files.

## Share a lake between machines

By default, a puddle's catalogue is a file on your machine. To use the same tables on several machines, keep the data in a bucket. Then put the catalogue where all the machines can reach it. You can use MotherDuck, as above, or a PostgreSQL database.

For MotherDuck, copy the `env:` settings in `phlo.yaml` and the project's secrets to the other machines. For PostgreSQL:

1. Store the database address as a secret, in the form `postgres:postgresql://USER:PASSWORD@HOST:5432/DATABASE`:

   ```bash
   uv run phlo secrets set DUCKLAKE_CATALOG
   ```

2. Give the catalogue a schema of its own in `phlo.yaml`. Do this before the first load, because Phlo does not find a catalogue that was made in another schema:

   ```yaml
   env:
     DUCKLAKE_METADATA_SCHEMA: ducklake
   ```

3. Use the same settings on every machine. The machines must share the record of runs as well: see [Run on several machines](run-phlo-on-dbos.md#run-on-several-machines).

## Back up

```bash
uv run phlo backup create
uv run phlo backup schedule enable
```

The first command makes a backup now. The second makes one every night. A backup holds the tables, their catalogue, the secrets and the record of every run. On a puddle, Phlo waits for loads that are running, and starts no new ones until it is done. See [Back up and restore](back-up-and-restore.md).

## What these stacks cannot do

- They have no branches. New data goes straight into the table, so [write-audit-publish](../concepts/write-audit-publish.md) and `approve=` need a lake.
- All tables share one history. When you delete old versions, they are deleted for every table.

## Related

- [DuckLake details](../reference/ducklake-details.md): where the files are, bucket settings, and how to read a table as it was on a date.
- [Run a puddle on Fly.io](run-a-puddle-on-fly.md), on a machine that sleeps between loads.
- [Move between stacks](move-between-stacks.md) when the project outgrows its stack.
