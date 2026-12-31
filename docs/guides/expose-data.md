# Expose data

There are four ways to let people and programs read your tables. Find the one you need in this table and follow only that section.

| Who reads | Use | Runs by default |
| --- | --- | --- |
| A BI tool, SQL client or another engine | [`phlo connect`](#connect-a-bi-tool-or-sql-client), straight to the query engine | Yes |
| An application that wants REST | [PostgREST](#serve-tables-over-rest) over published tables | No |
| An application that wants GraphQL | [Hasura](#serve-tables-over-graphql) over published tables | No |
| A script that wants assets, runs and previews | [The phlo API](#read-assets-through-the-phlo-api) | With Observatory |

REST and GraphQL read copies in Postgres, which answers many small lookups faster than Trino or DuckDB. You choose which tables to copy.

## Before you start

- The services are running and there is a table to share. The examples use `raw.events`.
- Decide who may read the data. In a plain project, nothing here asks for a sign-in; see [who can read what](#who-can-read-what).

## Connect a BI tool or SQL client

```bash
uv run phlo connect
uv run phlo connect metabase
```

The first command lists every tool phlo knows how to connect: Power BI, Tableau, Looker, Metabase, DBeaver, JDBC, DuckDB, Snowflake and others. The second prints the values to type into one of them:

```text
Metabase  through Trino SQL

  Host          localhost
  Port          10005
  Catalog       iceberg
  User name     phlo
  SSL / HTTPS   off
```

[Connect tools](connect-tools.md) covers read-only sign-ins and tools outside your network.

### Make dashboards in Superset

```bash
uv run phlo services add superset
```

This works on a puddle, a pond and a lake. Superset comes up with your tables already connected. On a lake, it sends its queries to Trino. On a puddle and a pond, DuckDB runs inside phlo's API, so Superset sends them to the API. You do not install a driver or type an address.

- **It only reads.** Loads carry on while people look at charts.
- **It sees what you let it see.** To hide columns or rows from Superset, name the user `superset` in your [access rules](../reference/access-policies.md#superset).
- **One chart can show up to 100,000 rows** on a puddle and a pond. Superset tells you when a query returns more than that, so add a `LIMIT` or group the rows.

[Metrics that you define](define-metrics.md) appear in Superset too. If you add Superset before your first load, run `uv run phlo semantic publish` once the tables are there.

## Publish tables to Postgres

REST and GraphQL serve the tables in the schema `marts` of the project's own PostgreSQL. You say in `phlo.yaml` which tables to copy there. This works the same on a puddle, a pond and a lake.

First add the tool that will read the copies, [PostgREST](#serve-tables-over-rest) or [Hasura](#serve-tables-over-graphql). On a puddle, this also adds PostgreSQL. Then name the tables:

```yaml
exports:
  tables:
    events:
      table: raw.events
      columns: [event_id, name, value]
      to: postgres
```

- `events` is a name that you choose. It becomes the name of the table in PostgreSQL and of its address in the API. It cannot be the name of an asset that you already have, such as a model.
- `table` is the table in your lakehouse, as `schema.table`.
- `columns` is optional. Without it, all columns are copied.
- `to: postgres` is the project's own PostgreSQL. phlo knows the address and the password.

```bash
uv run phlo run events
```

If the project has a [schedule](../reference/configuration.md#schedules), each scheduled run makes the copy again, right after the table itself.

**What readers see.** Each run replaces all rows in one step, so nobody reads half a copy. If you [hide columns or rows](secure-the-stack.md#limit-who-sees-which-data) of the table from anyone, the copy leaves them out for everyone, because whoever reads the copy sees all of it.

**When the columns change.** As long as the columns stay the same, the views, grants and indexes that you made on the copy stay too. If the columns change, the copy is made again from the start. This stops with an error while a view reads the copy. You also have to make your grants and indexes again.

**Large tables.** phlo holds the whole table in memory while it copies. For millions of rows, copy a summary, or fewer columns. On a lake, you can instead write an asset in Python that uses `publish_marts_to_postgres` from `phlo_trino.publishing`. It copies in small batches.

`uv run phlo exports test postgres` checks the connection. [Export and send files](export-files.md#export-a-table) has the other settings, and shows how to send the same table to other places as well.

## Serve tables over REST

```bash
uv run phlo services add postgrest
curl "http://localhost:3002/events?name=eq.alpha&select=event_id,value"
```

```json
[{"event_id":"1-2025-01-17","value":10},
 {"event_id":"1-2025-01-15","value":10}]
```

Every published table is a path. Filters, ordering and paging are query parameters, described in the [PostgREST documentation](https://docs.postgrest.org/). `http://localhost:3002/` returns an OpenAPI description of all of them.

A table that you publish under a new name appears by itself after about a second.

### Serve only chosen dbt models

In dbt, tag each model that people may read with `public`, `analyst` or `admin`. Then make a view for each tagged model:

```bash
uv run phlo postgrest generate-views --diff
uv run phlo postgrest generate-views --apply
```

The first command shows what would change, and the second makes the change. The views are in the schema `api`, so a request has to name that schema: `curl -H "Accept-Profile: api" http://localhost:3002/orders`. Anyone can read the `public` views. The others need a token whose `role` is `analyst` or `admin`, signed with the `jwt-secret` of PostgREST. The [README of `phlo-postgrest`](../../packages/phlo-postgrest/README.md#hardening) explains how to set that secret.

This does not restrict the schema `marts`. Anything you publish there can still be read without a token.

## Serve tables over GraphQL

Hasura does not work on a puddle. A puddle runs PostgreSQL without Docker, and that PostgreSQL lacks an extension that Hasura needs.

```bash
uv run phlo services add hasura
curl http://localhost:8082/v1/graphql \
  -d '{"query": "{ marts_events(limit: 2) { event_id value } }"}'
```

```json
{"data":{"marts_events":[{"event_id":"1-2025-01-17","value":10}, {"event_id":"1-2025-01-15","value":10}]}}
```

A field is named after its schema and table. After you publish a table under a new name, add it to the API:

```bash
uv run phlo hasura auto-setup
```

If a published table has a foreign key to another one, `auto-setup` links the two, so that one query can ask for, say, a customer together with their orders.

### Give a role fewer columns or rows

Describe in a file what each role may read, here `permissions.yaml`. This example lets anyone who has not signed in read two columns, and only the rows for one region:

```yaml
tables:
  marts.customers:
    select:
      anon:
        columns: [id, name]
        filter:
          region: {_eq: north}
```

```bash
uv run phlo hasura sync-permissions \
  --config permissions.yaml
uv run phlo hasura export --output hasura.json
```

The first command applies the file. The second saves all of Hasura's settings to `hasura.json`, where `select_permissions` lists what each role may now read. A role that the file does not name keeps the permissions it had. Write `filter` as described in the [Hasura documentation](https://hasura.io/docs/2.0/auth/authorization/permissions/row-level-permissions/).

You can keep `hasura.json` in git. To load it again, use `phlo hasura apply --input hasura.json`.

## Read assets through the phlo API

The phlo API serves what phlo knows about the data: assets, runs, checks, lineage and a preview of rows. Observatory is built on it. If `phlo services status` does not list it, run `phlo services add phlo-api`.

Every request names an environment. Ask for yours first:

```bash
curl http://localhost:4000/api/v1/environments
```

```json
{"items":[{"env":"sandbox","status":"available"}],"default_environment":"sandbox","promotion_source_environment":null,"timezone":"UTC"}
```

```bash
curl "http://localhost:4000/api/v1/assets?env=sandbox"
curl "http://localhost:4000/api/v1/assets/dlt_events/preview?env=sandbox&limit=2"
```

An environment that does not exist answers `403 access_denied`, not `404`. Outside development, send `Authorization: Bearer <token>` with every request. The [HTTP API reference](../reference/http-api.md) lists every route.

## Who can read what

All ports listen on this machine only unless you change that.

| Way in | Without sign-in, anyone who reaches it can |
| --- | --- |
| Trino | Read and change every table. |
| PostgREST, Hasura | Read published tables. Not write, and not see any other schema. |
| phlo API | In development, act as the development user. Otherwise, nothing. |

`phlo services init --auth` puts PostgREST, Hasura and the API behind one sign-in page, and `phlo services init --query-auth` gives Trino users and passwords. [Secure the stack](secure-the-stack.md) explains both.

## If something is missing

| You see | Do this |
| --- | --- |
| `PGRST205 Could not find the table` | Check that the export ran: `phlo logs --runs`. If it did, run `phlo postgrest reload-schema`. |
| `POSTGRES_PASSWORD is not set` from the export | The project has no PostgreSQL yet. Add PostgREST or Hasura first. |
| `field 'marts_...' not found` from GraphQL | Run `phlo hasura auto-setup`. |
| Connection refused | Run `phlo services status`, then `phlo services ports` for the port in use. |

## Related

- [Export and send files](export-files.md#4-store-the-passwords-of-the-destinations) to send files to a bucket, SFTP server or warehouse instead.
- [Define metrics](define-metrics.md) so every tool computes a number the same way.
- [Govern a data product](govern-a-data-product.md) to record an owner, an audience and a publication state for a table.
