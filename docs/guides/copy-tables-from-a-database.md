# Copy tables from another database

This guide copies a table from a database that you already have into your lakehouse, and keeps the copy up to date. It works for Postgres, MySQL, SQL Server, Oracle and [about thirty others](https://docs.slingdata.io/connections/database-connections).

[Sling](https://slingdata.io/), a tool made for moving whole tables quickly, does the copying. For Snowflake, BigQuery or Databricks, follow [Read from and deliver to warehouses](connect-warehouses.md) instead.

## Before you start

- A project. A puddle, a pond and a lake all work. 
- The address, user name and password of the database. A user that can only read is enough.

Add the package:

```bash
uv add phlo-sling
```

On a pond or a lake, restart the services, so that they install it too:

```bash
uv run phlo services restart
```

## 1. Store the address

Choose a name for the database, here `CRM`. Then store its address under that name:

```bash
uv run phlo secrets set CRM
```

Phlo asks for the value, which is the address. For Postgres it looks like this:

```text
postgresql://reader:password@db.example.com:5432/crm
```

The [Sling documentation](https://docs.slingdata.io/connections/database-connections) shows the address for each kind of database. The address, with its password, is kept with the project's secrets, not in your code.

On a lake, the load runs in a container, where `localhost` means the container itself. If the database runs on your own computer, write `host.docker.internal` instead of `localhost`. Docker Desktop and Colima know that name. On Linux, give it to the services first, [as for Airbyte](sync-airbyte-connections.md#1-tell-phlo-where-airbyte-is).

## 2. See which tables there are

```bash
uv run phlo sling discover crm --schema public
```

```text
Streams from crm:
| # | DATABASE | SCHEMA | NAME      | TYPE  |
| 1 | crm      | public | customers | table |
```

If this shows your tables, the address is right. Sling calls a table that it reads a *stream*.

## 3. Describe the copy

Save this as `workflows/ingestion/customers.py`:

```python
import phlo


@phlo.ingest.sling(
    stream_name="public.customers",
    table_name="customers",
    source_conn="CRM",
    group="crm",
    mode="incremental",
    primary_key="id",
    update_key="updated_at",
)
def customers(context):
    return None
```

- `stream_name` is the table in the other database, and `table_name` is the table that you get.
- `source_conn` is the name that you chose in step 1.
- `primary_key` is the column that no two rows share. A row that has been copied before is updated, not added again.
- `update_key` is a column that grows when a row changes.

The function can stay empty, because the decorator above it says everything.

## 4. Run it

```bash
uv run phlo materialize sling_customers
uv run phlo query "SELECT * FROM raw.customers LIMIT 5"
```

The asset is the thing that you run. Phlo names it by putting `sling_` in front of the table's name.

The first run copies every row. A later run copies only the rows whose `updated_at` is equal to or later than the latest one already copied.

To copy every morning at six, add `cron="0 6 * * *"` to the decorator.

## Choose how to copy

| `mode` | What a run does | Choose it when |
| --- | --- | --- |
| `incremental` | Copies new and changed rows | The table is large and has a column such as `updated_at` |
| `full-refresh` | Copies all rows and replaces the table | The table is small, or rows get deleted |

An incremental copy does not notice when a row is deleted in the other database: the row stays in yours. If deletes matter, use `full-refresh`. To keep the deleted rows and mark them, add [`change_tracking={"soft_delete": True}`](control-how-rows-are-written.md) to it.

### Copy only some rows or columns

`select` names the columns to copy, and `where` is a condition in the SQL of the other database:

```python
@phlo.ingest.sling(
    stream_name="public.orders",
    table_name="orders",
    source_conn="CRM",
    group="crm",
    mode="full-refresh",
    primary_key="id",
    select=["id", "customer_id", "total"],
    where="status <> 'draft'",
)
def orders(context):
    return None
```

If a value has to be worked out in Python, return it from the function, for example `return {"where": "id > 100"}`.

### Hide personal data

`pii={"email": "hash"}` works as it does for [every other load](secure-the-stack.md). The real value never reaches a table that people can query.

## Copy once, without code

For a single copy, name both sides in one command. This one writes to a second database, stored as `REPORTS`:

```bash
uv run phlo sling run \
  --source CRM --stream public.customers \
  --target REPORTS --object public.customers \
  --mode full-refresh
```

Sling can also read a list of copies from a file, called a *replication*. `uv run phlo init shop --template sling-replication` makes a project with an example in `replication/sling.yaml`:

```bash
uv run phlo sling run --replication replication/sling.yaml
```

Copies made with `phlo sling run` go straight from one side to the other. They are not assets, so Phlo does not schedule them, check them or show them on the map.

## If it does not work

| What you see | What to do |
| --- | --- |
| `discover` does not find the connection | Compare the name with `uv run phlo secrets list`. |
| Connection refused | Check the host and port. Inside a container, `localhost` means the container itself. |
| `Incremental mode requires an update_key` | Name the column in `update_key`, or use `full-refresh`. |
| A changed row does not arrive | Look at its `update_key` in the other database. If it did not change when the row did, use `full-refresh`. |

## Related

- [Options of `@phlo.ingest.sling`](../reference/python-api.md)
- [Control how rows are written](control-how-rows-are-written.md)
- [Full and incremental loads](../concepts/full-and-incremental-loads.md) explains both and when each goes wrong
