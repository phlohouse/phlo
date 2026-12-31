# Govern a data product

When several people use a table, they need to know who looks after it, how fresh it is and whether it is ready to use. This guide writes that down next to the code, and moves the table through review to published.

## Before you start

You need a project and a table. If the project has services, they have to run. The example uses the load `dlt_events` and its table `raw.events`. Put your own names in their place.

## 1. Say who owns the table and who uses it

Create `domains/csv/product.py`, in the folder of the table's domain:

```python
import phlo
from phlo.contracts import Consumer, SLA


@phlo.contract(
    table="dlt_events",
    owner="data-platform",
    consumers=[Consumer(name="analytics", usage="daily reporting")],
    sla=SLA(freshness_hours=24),
    metadata={"classification": "internal"},
)
@phlo.access(table="dlt_events", roles=["analyst"])
@phlo.publish(table="dlt_events", audience=["analytics"], owner="data-platform")
def governed_events():
    """Describe the dlt_events governance surface."""
```

| Setting | Meaning |
| --- | --- |
| `table` | The table, such as `raw.events`, or the asset that writes it, such as `dlt_events`. |
| `owner` | The person or team who looks after it. |
| `consumers` | Who uses it, and for what. |
| `sla` | What users can expect. Here, data that is at most 24 hours old. |
| `classification` | How sensitive the data is, in your own words. Say `pii=True` as well if it has personal data. |
| `audience` | Who it is published for. |
| `roles` | Who should be able to read it. A published table needs this. |

This code does not load anything. It only describes the table.

## 2. Check it


```bash
uv run phlo governance check
```

`Governance check passed` means nothing important is missing, and tells you how many tables were checked. The command fails when something is missing or a pipeline has an error, so you can also run it in CI.

## 3. Load the table and see its state

A table can only be published after its checks pass, so load it first:

```bash
uv run phlo run dlt_events --partition 2025-01-15
```

phlo calls a table with this information a data product. These commands keep their records in PostgreSQL. A puddle has none until you run `uv run phlo services add phlo-api`.

List the data products, then look at one:

```bash
uv run phlo products list
uv run phlo products inspect dlt_events
```

`State` is `open`: nobody has looked at it yet. Under `Ready` you see what still has to happen before it can be published.

## 4. Publish it

See what the table has and what it still needs. This changes nothing:

```bash
uv run phlo products publish dlt_events --dry-run
```

Then publish it:

```bash
uv run phlo products publish dlt_events
```

You can also open the table's page under **Data**, then **Data products**, and choose **Publish**, or ask [Flo](ask-flo.md). Flo shows you the request first, and nothing happens until you approve it.

phlo stops when the table has no owner, when nothing says how sensitive it is, or when a check of its last load failed. It then says what is missing and publishes nothing.

phlo records who published the table and when. The records are in the project's PostgreSQL, or in `.phlo/state/records.sqlite` on a [puddle](run-a-puddle-or-pond.md). If you [decide who may do what](secure-the-stack.md#decide-who-may-do-what), the person needs permission to publish.

### When someone else has to approve

If you [require a review](change-a-model.md#require-a-review), nobody can publish a table on their own. When the first person chooses **Publish**, that asks for a review. The table then waits until a second person chooses **Publish**, which approves and publishes it. `phlo products publish` works the same way, and so does `promote` below.

### One step at a time

Publishing has four steps, and you can also run them one at a time. Until a table is approved, its name starts with `candidate:`. Someone claims it, reviews it and promotes it. It then becomes a `draft` under its own name, ready to publish:

```bash
uv run phlo products transition candidate:dlt_events claim --expected-state open --action-id claim-events-1
uv run phlo products transition candidate:dlt_events review --expected-state claimed --action-id review-events-1
uv run phlo products transition candidate:dlt_events promote --expected-state review --action-id promote-events-1
uv run phlo products transition dlt_events publish --expected-state draft --action-id publish-events-1
```

To turn a table down, use `reject` in place of `promote`. To take a published table out of use, use `retire`.

- `--expected-state` is the state that the data product is in now. If someone else has changed it since, the command stops.
- `--action-id` is a name you choose. If you run the command twice with the same one, it takes effect once.

## 5. Look at it

In Observatory, at `http://localhost:3001`, open the table. It now shows the owner, the consumers and how fresh the data should be. It is also in the list under **Data**, then **Data products**, with what still has to happen before it can be published.

## Name an owner in Observatory

You can also name a table's owner without changing any code. In Observatory, open the table and select **Choose an owner**. If the table already has an owner, select the pencil beside the name. Pick one of the suggested owners, type a name, or choose **Me**.

phlo saves the owner in your project, in the table's file in `descriptions/`:

```yaml
table: raw.events
owner: data-platform
```

This owner wins over one set in the code, and `phlo governance check` uses it too. If you remove it, phlo uses the owner from the code again. If you [require a review](change-a-model.md#require-a-review), a new owner waits for one.

In the same way, you can [set when a table counts as late](../concepts/freshness-and-service-levels.md#how-phlo-does-it). You can also [say what it is](ask-flo.md#descriptions-without-a-model).

## Say which domain a table is in

A domain is what a table is about, such as Shop or Diabetes. Observatory puts the tables of each domain under one heading, so that you can tell them apart. phlo looks for a table's domain in these places, in this order, and uses the first one that it finds:

1. The domain that somebody chose, in Observatory or on the command line.
2. A `domain` that the code gives: under `meta` of a dbt model, or as a tag of an asset.
3. The folder in `domains/` that holds the code, or else the [`group` of the load](ingest-data.md). Names that only say how far the data has come, such as `gold` or `staging`, do not count.
4. The domain of the tables it is built from. If those are in more than one domain, the table is listed under **No domain**.

To change it in Observatory, open the table and select the pencil beside its domain. The tables built from it change too, unless they have a domain of their own. To remove your choice, choose **Let phlo find it**.

You can do the same for several tables at once on the command line. Here two tables of a glucose monitor go in Diabetes:

```bash
uv run phlo assets domain Diabetes dlt_entries dlt_profiles
uv run phlo assets list --domain Diabetes
uv run phlo assets domain "" dlt_entries
```

The last command removes your choice, so that phlo finds the domain again. phlo saves your choice as `domain` in the table's file in `descriptions/`. If you [require a review](change-a-model.md#require-a-review), a new domain waits for one.

A domain is only used to group tables. It does not change who owns them or who may see them.

## Group tables into a data product

A data product puts tables that belong together under one name, with an owner and a purpose. You make one in Observatory:

1. Open **Data**, then **Data products**, and choose **New data product**.
2. Give it a name, a short name for addresses, and an owner. Say who may know about it under **Data class**.
3. Say what it is for, and choose its tables. Then choose **Continue**.
4. Check what it says, and save it.

It is saved as a draft. On its page you can change it, ask questions about its tables, or put it in the archive. The page also says what each table still needs before it can be published.

To publish it, choose **Publish** on its page. phlo shows what each table has and what it lacks, and then publishes all of its tables in one step. If one of them lacks something, none is published. From the command line, use its short name:

```bash
uv run phlo products publish shop
```

A data product gives nobody access to its tables, and you cannot share one from Observatory yet. To let people read the tables, [give them a role](../reference/auth-and-access.md#change-who-may-do-what).

## Related

- [Governance and data products](../concepts/governance-and-data-products.md)
- [Sign-in and permissions](../reference/auth-and-access.md)
- [Configuration tenant scope](../reference/configuration.md#tenant-scope)
