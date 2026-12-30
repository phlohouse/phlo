# phlo-core-plugins

Core plugins for phlo (quality checks, source connectors, and Ollama for [Flo, the AI helper](https://phlohouse.com/docs/guides/ask-flo)).

## Description

Provides built-in quality check plugins and source connectors. These are registered via entry points and auto-discovered at runtime.

## Installation

```bash
uv add phlo-core-plugins
# or included with phlo by default
```

## Auto-Configuration

This package is **fully auto-configured**:

| Feature               | How It Works                                            |
| --------------------- | ------------------------------------------------------- |
| **Quality Checks**    | Auto-registered via `phlo.plugins.quality` entry points |
| **Source Connectors** | Auto-registered via `phlo.plugins.sources` entry points |

## Quality Check Plugins

| Check              | Entry Point            | Description              |
| ------------------ | ---------------------- | ------------------------ |
| `null_check`       | `phlo.plugins.quality` | Validates no NULL values |
| `uniqueness_check` | `phlo.plugins.quality` | Validates unique values  |
| `schema_check`     | `phlo.plugins.quality` | Validates a schema       |
| `freshness_check`  | `phlo.plugins.quality` | Validates data freshness |

## Source Connector Plugins

| Connector  | Entry Point            | Description                |
| ---------- | ---------------------- | -------------------------- |
| `rest_api` | `phlo.plugins.sources` | Generic REST API connector |

## Services

| Service  | What it does                                                                        |
| -------- | ----------------------------------------------------------------------------------- |
| `ollama` | Runs a language model for Flo. `phlo assistant use here` adds it when you need it |

## Usage

### Quality Checks

```python
import phlo
from phlo.quality import NullCheck, UniqueCheck


@phlo.quality.pandera(
    table="bronze.users",
    checks=[
        NullCheck(columns=["id"]),
        UniqueCheck(columns=["email"]),
    ],
)
def validate_users():
    pass
```

### Source Connectors

```python
import phlo
import pandera.pandas as pa
from phlo_core.sources.rest_api import RestAPIPlugin


class User(pa.DataFrameModel):
    id: int
    name: str


@phlo.ingest.dlt(
    table_name="users",
    unique_key="id",
    group="crm",
    validation_schema=User,
    partitioned=False,
)
def users():
    return RestAPIPlugin().fetch_data(
        {"url": "https://api.example.com/users", "records_path": "data.items"}
    )
```

## Entry Points

- `phlo.plugins.quality` - Quality check plugins
- `phlo.plugins.sources` - Source connector plugins
