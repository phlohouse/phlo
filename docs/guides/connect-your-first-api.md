# Load from an API

This guide loads one day of New York City's public 311 service requests into a table: about 10,000 rows from an open API that needs no account. phlo generates the code, you adjust it to the API, and you run it twice to see that a second run adds no duplicates. At the end you swap in your own API.

## Before you start

You need a project. If you have none, [create one](../getting-started/first-pipeline.md#create-the-project). Run every command in its folder. On a pond or a lake, start its services first (`uv run phlo services start`).

## 1. Look at the API first

To load an API one day at a time, you need to know three things: which field identifies a record, how to ask for one day, and how to get the next page of results. Request two records to find out:

```bash
curl -G "https://data.cityofnewyork.us/resource/erm2-nwe9.json" \
  --data-urlencode '$select=unique_key,created_date,complaint_type,borough' \
  --data-urlencode "\$where=created_date between '2025-01-15T00:00:00' and '2025-01-15T23:59:59.999'" \
  --data-urlencode '$limit=2'
```

```json
[{"unique_key":"63773339","created_date":"2025-01-15T23:59:54.000","complaint_type":"UNSANITARY CONDITION","borough":"BRONX"},
 {"unique_key":"63773750","created_date":"2025-01-15T23:59:45.000","complaint_type":"Noise - Residential","borough":"BROOKLYN"}]
```

Here, the field `unique_key` identifies a record, `$where` selects a day, and `$limit` with `$offset` fetches one page after another.

## 2. Generate the code

Tell phlo what to call the table, which field identifies a record, how often to run, and which columns to expect:

```bash
uv run phlo pipeline create \
  --provider dlt \
  --domain nyc \
  --table service_requests \
  --unique-key unique_key \
  --cron "0 6 * * *" \
  --api-base-url "https://data.cityofnewyork.us/resource/" \
  --field created_date:datetime \
  --field complaint_type:str \
  --field "borough:str?"
```

The `?` marks a column that may be null. The command creates three files:

```text
domains/nyc/schemas.py                    the columns a batch must have
domains/nyc/ingest/service_requests.py the asset that calls the API
tests/test_nyc_service_requests.py          a test of the schema
```

## 3. Match the asset to the API

The generated code cannot know this API's path, parameter names or paging rule. Open `domains/nyc/ingest/service_requests.py` and replace the function body:

```python
def service_requests(partition_date: str):
    start_time = f"{partition_date}T00:00:00"
    end_time = f"{partition_date}T23:59:59.999"

    return rest_api(
        client={"base_url": "https://data.cityofnewyork.us/resource/"},
        resources=[
            {
                "name": "service_requests",
                "endpoint": {
                    "path": "erm2-nwe9.json",
                    "params": {
                        "$select": "unique_key,created_date,complaint_type,borough",
                        "$where": f"created_date between '{start_time}' and '{end_time}'",
                        "$order": "unique_key",
                    },
                    "paginator": {
                        "type": "offset",
                        "limit": 5000,
                        "limit_param": "$limit",
                        "offset_param": "$offset",
                        "total_path": None,
                    },
                },
            }
        ],
    )
```

Leave the `@phlo.ingest.dlt(...)` block above the function as it is. Two details matter:

- `$select` asks only for the columns in the schema. phlo refuses a batch with columns the schema does not declare, so a change at the source cannot slip into the table unnoticed.
- `$order` keeps the rows in the same order from page to page. Without it, some rows can be skipped or read twice.

## 4. Check it before you run it

These two commands test the schema and check the code for mistakes. Neither calls the API:

```bash
uv run pytest tests/test_nyc_service_requests.py -q
uv run phlo pipeline check domains/nyc/ingest/service_requests.py
```

The check ends with the command to run next:

```text
✓ domains/nyc/ingest/service_requests.py is valid

  Loads with   dlt
  Schema       domains/nyc/schemas.py

  phlo run dlt_service_requests   load the data
```

## 5. Load one day

Load 15 January:

```bash
uv run phlo run dlt_service_requests --partition 2025-01-15
```

```text
✓ dlt_service_requests loaded  9.8 s

  Partition   2025-01-15
  Rows        10,110
  Checks      1 passed
```

Ask the table a question:

```bash
uv run phlo query \
  "SELECT complaint_type, count(*) AS requests FROM raw.service_requests GROUP BY 1 ORDER BY 2 DESC LIMIT 3"
```

```text
complaint_type       requests
HEAT/HOT WATER           2228
Illegal Parking          1468
Noise - Residential       638
```

The city corrects old records from time to time, so your counts can differ slightly.

## 6. Check that running it again is safe

Load the same day a second time:

```bash
uv run phlo run dlt_service_requests --partition 2025-01-15
```

Then run `uv run phlo logs --run last`. The commit line in the log now reads `+10,110 -10,110 rows`: each row replaced itself, because `unique_key` identifies it. The table still holds 10,110 rows. Do this check for every new source before you let its schedule run.

## Use your own API

Repeat the steps with your API, starting from step 1. Most APIs differ from this one in one of three ways.

**The API needs a token.** Store it in the project's secrets, then start the services again so that Dagster receives it. The first command asks for the value without showing it:

```bash
uv run phlo secrets set ACCOUNTS_API_TOKEN
uv run phlo services start
```

Read it when the asset runs, and pass it to the client:

```python
import os

client = {
    "base_url": "https://api.example.com/v1/",
    "auth": {"type": "bearer", "token": os.environ["ACCOUNTS_API_TOKEN"]},
}
```

Never put a token in `phlo.yaml`, a pipeline, or a test. [Manage secrets](manage-secrets.md) covers rotation and encryption.

**The records are inside another object.** For a response such as `{"data": [...], "next": "..."}`, add `"data_selector": "data"` to the endpoint, and choose the paginator that follows its links. dlt documents [every paginator and selector](https://dlthub.com/docs/dlt-ecosystem/verified-sources/rest_api/basic).

**The API cannot filter by date.** Add `partitioned=False` to the `@phlo.ingest.dlt(...)` block, remove the `partition_date` argument, and load everything on each run. [Control how rows are written](control-how-rows-are-written.md) explains how to write only what changed.

## If it fails

| What you see | What it means |
| --- | --- |
| `401` or `403` | The token is missing or wrong. Check it with `phlo secrets get`, then run `phlo services start` again. |
| `Unexpected columns for raw...` | The API returned a column the schema does not declare. Add the column, or stop requesting it. |
| `10 of 10,110 rows failed` | A value broke the schema. The message names the column, the rule, and the number of rows. |
| Success with 0 rows | The date filter or the record selector does not match the API. Repeat the request with `curl`. |

`uv run phlo why dlt_service_requests` explains the latest failure and what to do about it.

## Next

- [Add quality checks](add-quality-checks.md) to catch bad values as well as bad types.
- [Write a load in Python](ingest-data.md) covers schedules, backfills, and sources that are not APIs.
- [Test a project](test-a-project.md) shows how to test paging and response handling without calling the API.
