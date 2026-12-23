# Govern a dataset

When several people use a table, they need to know who looks after it, how fresh it is and whether it is ready to use. This guide writes that down next to the code, and moves the table through review to published.

## Before you start

You need a project with its services running and a table. The example uses the load `dlt_events` and its table `raw.events`. Put your own names in their place.

## 1. Say who owns the table and who uses it

Create `workflows/governed_table.py`:

```python
import phlo
from phlo.contracts import Consumer, SLA


@phlo.contract(
    table="dlt_events",
    owner="data-platform",
    consumers=[Consumer(name="analytics", usage="daily reporting")],
    sla=SLA(freshness_hours=24),
)
@phlo.publish(table="dlt_events", audience=["analytics"], owner="data-platform")
def governed_events():
    """Describe the dlt_events governance surface."""
```

| Setting | Meaning |
| --- | --- |
| `table` | The asset that writes the table. It must match exactly. |
| `owner` | The person or team who looks after it. |
| `consumers` | Who uses it, and for what. |
| `sla` | What users can expect. Here, data that is at most 24 hours old. |
| `audience` | Who it is published for. |

This code does not load anything. It only describes the table.

## 2. Check it


```bash
uv run phlo governance check
```

`Governance check passed` means nothing important is missing, and tells you how many tables were checked. The command fails when something is missing or a workflow has an error, so you can also run it in CI.

## 3. See the state of the table

Phlo calls a table with this information a dataset. List them, then look at one:

```bash
uv run phlo dataset list
uv run phlo dataset inspect dlt_events
```

Note the state. A new dataset is a `draft`.

## 4. Change its state

The actions are `claim`, `review`, `promote`, `reject`, `publish` and `retire`. To publish the draft:

```bash
uv run phlo dataset transition dlt_events publish --expected-state draft --action-id publish-dlt-events-1
```

- `--expected-state` is the state you saw in step 3. If someone else has changed it since, the command stops.
- `--action-id` is a name you choose. If you run the command twice with the same one, it takes effect once.

Phlo records who made the change and when. The person needs permission to make it, if you [decide who may do what](secure-the-stack.md#decide-who-may-do-what).

## 5. Load the table and look at it


```bash
uv run phlo materialize dlt_events --partition 2025-01-15
```

In Observatory, at `http://localhost:3001`, open the table. It now shows the owner, the consumers and how fresh the data should be.

## Related

- [Governance and datasets](../concepts/governance-and-datasets.md)
- [Sign-in and permissions](../reference/auth-and-access.md)
- [Configuration tenant scope](../reference/configuration.md#tenant-scope)
