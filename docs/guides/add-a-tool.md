# Add or remove a tool

A tool is something you add to a lakehouse, such as Superset for dashboards, Kafka for events or Fivetran for loads. This guide shows how to see what a tool would change, add it, and take it out again.

You can do this from Observatory, on **Lakehouse**, then **Tools**. Only administrators see it. The commands below do the same. You can also ask [Flo](ask-flo.md#let-the-chat-install-what-it-needs), phlo's AI helper. It offers a tool when your job needs one.

To stop a tool for a while and keep it, use **Lakehouse**, then **Services**. See [Start, stop or restart a service from the browser](monitor-and-debug.md#start-stop-or-restart-a-service-from-the-browser).

## Before you start

- Run the commands in the project's folder.
- On a pond or a lake, start the services with `uv run phlo services start`.
- Commit your changes to git, because a tool changes `phlo.yaml`, and often `pyproject.toml` and `uv.lock`.

### On a puddle

A puddle runs without Docker, and most tools need it. When you add one, that tool runs in a container and everything else stays as it is. So you need Docker or Podman from then on, but only for that tool. Without either, phlo says so and changes nothing.

Superset, notebooks, ClickHouse, ClickStack, Kafka, pgweb, phlo-observe and PostgREST work this way. A few tools do not work on a puddle, and the list says why for each. OpenMetadata, for example, gets its tables from Nessie, and a puddle has no Nessie. [Move the project](move-between-stacks.md) to a lake to use those.

### Tools that run nothing

Some tools are just a package, and your pipelines do the work. These are Airbyte, Fivetran, Files, Sling, Snowflake, BigQuery, Databricks, OpenTelemetry and the MCP server. They need no Docker and work on every stack.

You add and remove them with the same commands and on the same page. Adding one puts its package in `pyproject.toml` and restarts anything that reads the project's packages. phlo then tells you which guide explains how to use it.

### What is not on the list

- Storage, the table catalogue, the query engine and whatever runs your pipelines are part of the stack. See [Move between stacks](move-between-stacks.md).
- Alerts, sign-in and secret vaults come with every project. See [Send alerts](send-alerts.md), [Secure the stack](secure-the-stack.md) and [Manage secrets](manage-secrets.md).

## 1. See the tools

```bash
uv run phlo services tools
```

Each one has a line that says what it is for, and whether it runs here.

Pick a tool on the Tools page to read more about it. The page says what you will see after you add it, and what you have to do before you can use it. Many tools have their own website and add nothing to Observatory. The page tells you when that is so.

## 2. See what adding one changes

```bash
uv run phlo services add superset --check
```

This changes nothing. It tells you what you will see and what to do after you add the tool. It also lists:

- the services that start, and those that start again
- the packages that the project gets
- the passwords that phlo makes
- the settings that only you can fill in
- a port that another program already uses

The first check of a tool that is not installed can take a minute, because phlo has to download its package to read it. Your project does not get the package yet.

## 3. Add it

```bash
uv run phlo services add superset
```

phlo starts only what is new, and then tells you what to do first. Some tools are not much use without another one, so phlo adds that one too. Grafana, for example, brings Prometheus, Loki and Alloy, because it shows what they collect. Your other services keep running, except those the check named.

If the tool does not start, phlo shows the last lines of its log and puts everything back: files, packages and containers. A tool that is only slow stays, with a warning after five minutes.

### Add any Python package

You can add a package that is not a tool with one command. Use `--check` to see what would change. Use `--restart` to start again the services that read the project's packages:

```bash
uv run phlo packages install beautifulsoup4 lxml --check
uv run phlo packages install beautifulsoup4 lxml --restart
```

## Remove it

```bash
uv run phlo services remove superset --check
uv run phlo services remove superset
```

What needs the tool goes with it, and so do helpers that only it used. The check names them. The data of the tool stays on the disk, and is back when you add the tool again. The package stays in the project too.

If the tool is just a package, removing it does take the package out of the project. Pipelines that use it will stop working, so change them first. If another package brought it in, it stays, and phlo tells you.

To delete that data as well, first remove the tool, then run `uv run phlo storage show`. It lists the data under a name that starts with `leftover:`, such as `leftover:superset-home`. To delete it for good, run `uv run phlo storage clear` followed by that name.

## Start a tool over

If a tool's data is broken, or you want to try something from the beginning, delete the data and start again. This cannot be undone, so check first what would be deleted. The first command below only shows that:

```bash
uv run phlo services reset superset --dry-run
uv run phlo services reset superset
uv run phlo services start
```

Do not do this to `postgres`, `nessie` or the object store, because they hold your tables or the list of them. Always give a name: without one, `phlo services reset` deletes the data of every service, including your tables. If you may want any of it back, [make a backup](back-up-and-restore.md) first.

## If it does not work

| You see | Do this |
| --- | --- |
| The tool needs a port that another program uses | Stop that program, or run `uv run phlo services ports` to see which setting changes the port. |
| The tool was added but not started until it is configured | Set what the message names, then run `uv run phlo services start`. |
| The list says the tool is failing | Run `uv run phlo services logs superset`. |

## Related

- [Connect BI tools and SQL clients](connect-tools.md) that run outside your stack
- [Use notebooks](use-notebooks.md)
- [Add observability](add-observability.md)
- [Write a plugin](write-a-plugin.md) to add a tool of your own
