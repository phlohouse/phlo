# phlo-lineage

Records which table each run read and wrote, for phlo.

## Description

Keeps in PostgreSQL what every load, model and publish step reads and writes. `phlo lineage` then says what a table is built from and what depends on it. With dbt, it also matches columns by name. [See what a table is built from](../../docs/guides/see-what-a-table-is-built-from.md) has the steps.

## Installation

```bash
uv add phlo-lineage
# or
phlo packages install lineage
```

## Configuration

| Variable         | Default | Description                      |
| ---------------- | ------- | -------------------------------- |
| `LINEAGE_DB_URL` | the stack's PostgreSQL | PostgreSQL address of the lineage store. Store it with `phlo secrets set LINEAGE_DB_URL` if the project has no PostgreSQL. |

## Auto-Configuration

There is nothing to write in your code:

| Feature               | How It Works                                                  |
| --------------------- | ------------------------------------------------------------- |
| **Hook Registration** | Receives `lineage.edges` events via HookBus                   |
| **Event Capture**     | Records what loads, phlo-transform, dbt and publishing read and wrote |

> **Note:** Without a PostgreSQL database, nothing is recorded, and runs go on as before.

### Event Flow

```
Ingestion/Transform → emit lineage.edges → LineageHookPlugin → PostgreSQL
```

## Usage

### CLI Commands

```bash
# Query lineage for a table
phlo lineage inspect bronze.users

# What a change to it would reach
phlo lineage impact bronze.users

# Write its part of the graph to a file
phlo lineage export bronze.users --format json --output users.json
```

### Programmatic

```python
from phlo_lineage import get_lineage_graph

graph = get_lineage_graph()

# What an asset reads, directly or through others
upstream = graph.get_upstream("fct_orders")

# What depends on it, one step away
downstream = graph.get_downstream("dlt_raw_events", depth=1)
```

## Entry Points

- `phlo.plugins.cli` - Provides `lineage` CLI commands
- `phlo.plugins.hooks` - Provides `LineageHookPlugin` for event capture
