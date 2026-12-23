# Test a project

You can find most mistakes before you load anything: a wrong column, a missing page of results, a check that never fails. This guide adds tests to your project. They run in seconds and do not need Docker.

The examples test `csv_events`, a function that loads two rows from a CSV file. Put your own function and columns in their place.

## 1. Test what an asset returns

An ingestion asset is still an ordinary function. Call it with a date and look at the rows. Create `tests/test_events.py`:

```python
from workflows.ingestion.csv.events import csv_events


def test_each_row_gets_an_id_for_its_day():
    rows = list(csv_events("2025-01-15"))

    assert [row["event_id"] for row in rows] == ["1-2025-01-15", "2-2025-01-15"]
```

```bash
uv run phlo test
```

A new project has no tests, and `phlo test` says so and passes. From now on it fails when a test fails.

## 2. Test the schema

Check that the schema refuses the data you never want, as well as accepting the data you do:

```python
import pandas as pd
import pandera.errors
import pytest

from workflows.schemas.csv import EventsSchema


def test_an_event_without_a_name_is_refused():
    frame = pd.DataFrame({"event_id": ["1"], "id": [1], "name": [None], "value": [10]})

    with pytest.raises(pandera.errors.SchemaError, match="name"):
        EventsSchema.validate(frame)
```

Test a function from [`quality_checks`](add-quality-checks.md#2-check-the-batch-as-a-whole) in the same way. Pass it a small DataFrame, and expect `None` or the message.

## 3. Test an API without calling it

A test that calls the real API is slow, and fails when the vendor does. Replace the API with recorded responses, using the `responses` package:

```bash
uv add --dev responses
```

This test proves that the asset from [Load from an API](connect-your-first-api.md) reads every page and asks for the right day:

```python
import responses
from responses import matchers

from workflows.ingestion.nyc.service_requests import service_requests

URL = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"


@responses.activate
def test_every_page_is_read():
    full_page = [{"unique_key": str(n)} for n in range(5000)]
    pages = {0: full_page, 5000: [{"unique_key": "5000"}], 10000: []}
    for offset, page in pages.items():
        responses.get(
            URL,
            json=page,
            match=[matchers.query_param_matcher({"$offset": offset}, strict_match=False)],
        )

    rows = list(service_requests("2025-01-15"))

    assert len(rows) == 5001
    assert "2025-01-15T00:00:00" in responses.calls[0].request.params["$where"]
```

## 4. Check the definitions

Two commands check the parts that Phlo reads, without running anything:

```bash
uv run phlo workflow check workflows/ingestion/
uv run phlo schema validate workflows/schemas/csv.py
```

`workflow check` imports each workflow, checks its cron expression and its arguments, and compares it with its schema. `schema validate` checks the fields and constraints of one schema file.

## 5. Run it all in CI

No step above needs the stack, so any CI runner will do. For GitHub Actions:

```yaml
name: test
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uv sync
      - run: uv run phlo workflow check workflows/ingestion/
      - run: uv run phlo test
```

## Choose which tests run

| Command | Runs |
| --- | --- |
| `phlo test events` | Only `tests/test_events.py`. |
| `phlo test -m integration` | Only tests marked `@pytest.mark.integration`. |
| `phlo test --local` | Everything except the integration tests. |
| `phlo test --coverage` | Everything, and reports the lines of `workflows/` that no test reached. |

Mark a test `integration` when it needs the running stack, and leave it out of the CI job above.

## Test code that queries the lakehouse

If your function itself reads a table or runs a query, add `phlo-testing` with `uv add --dev phlo-testing`. It has fake versions of these services, such as `MockIcebergCatalog` and `MockTrinoResource`, and `test_asset_execution` runs an asset against them. If your function only returns rows, you do not need this.

## Run Dagster without its container

On a lake, Dagster runs in a container, and you restart it after each change. When you change code a lot, run it directly on your machine instead. The other services stay in containers:

```bash
uv run phlo services start
uv run phlo services stop --service dagster
uv run phlo dev --port 10006
```

The second command stops the Dagster in the container, so that yours can use its port. Leave the third one running, and open `http://localhost:10006`. If your code is not in `workflows/`, add `--workflows-path` with its folder.

- Runs you start this way are kept in `.phlo/state/dagster/`. The Dagster in the container has its own history and does not show them. To keep them in another folder, set `DAGSTER_HOME`.
- You can also run the API, Observatory and SeaweedFS without containers: `uv run phlo services start --native`. Observatory needs `uv add "phlo-observatory[native]"` for this. Trino and most other services always need containers.
- If the command says that `pyproject.toml` is not found, you are not in your project's folder.

## Related

- [Add quality checks](add-quality-checks.md) to test the data itself on every run.
- [Evolve a schema](evolve-a-schema.md#check-changes-in-ci) to catch a breaking schema change in a pull request.
- [Monitor and debug](monitor-and-debug.md) when a run fails anyway.
