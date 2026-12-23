# Export files

An export asset writes a set of files, such as a CSV and a summary, and publishes them together. A reader gets the whole new set or the whole old one, never a mix, even if the run fails halfway.

## Before you start

You need a project with its services running, and a table to export. The example uses `raw.events`.

## 1. Write the export

Save this as `workflows/exports.py`:

```python
import csv
import json

import phlo
from phlo.exports import ExportContext


@phlo.export(
    name="event_report",
    destination=".phlo/exports",
    outputs={"events": "events.csv", "summary": "summary.json"},
    depends_on=["dlt_events"],
    resources=["trino"],
)
def event_report(context: ExportContext) -> None:
    query = context.select("raw.events", ["id", "name", "value"])
    rows = context.runtime.resources["trino"].execute(query)

    with (context.staging_dir / "events.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["id", "name", "value"])
        writer.writerows(rows)

    summary = {"rows": len(rows)}
    (context.staging_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
```

- `outputs` names every file the export promises. If one is missing when the function returns, the run fails and nothing is published.
- `context.staging_dir` is where you write them. Create folders inside it for nested paths, and close each file.
- `depends_on` runs the export after the assets it reads.
- `cron`, which is not used here, runs the export on a schedule, such as `cron="0 6 * * *"`. Give it the same time as the table it reads, and it runs right after that table.
- `resources` names what the function uses. `trino` runs a query and returns a list of rows.

### Why use `context.select`

The files leave your stack, so nobody can check later who reads them. `context.select(table, columns)` writes the query with the table's [access policy](../reference/configuration.md#column-masks-and-row-filters-access_policies) applied: masked columns stay masked and filtered rows are left out. Without a policy it is a plain `SELECT`. A query you write yourself reads the raw table.

## 2. Run it

```bash
uv run phlo services restart --service dagster-code
uv run phlo materialize event_report
```

```text
.phlo/exports/event_report/
├── current.json
└── runs/
    └── 0d3225.../
        ├── events.csv
        ├── summary.json
        └── manifest.json
```

Each run gets its own folder, which is never changed afterwards. `current.json` names the newest complete run. It is replaced last, in one step. Old runs are kept until you delete them.

## 3. Read the current set

```python
from pathlib import Path

from phlo.exports import resolve_export_manifest

manifest = resolve_export_manifest(".phlo/exports", "event_report")
for artifact in manifest.artifacts:
    print(artifact.metadata["name"], artifact.size_bytes, artifact.checksum)
    text = Path(artifact.uri).read_text(encoding="utf-8")
```

Call `resolve_export_manifest` once and read every file from the result. If you look up the current run again for each file, another run can publish in between and you read two halves of different sets.

`artifact.uri` is the path where the export ran. In the default stack that is inside the container, under `/app`. From your own machine, read `manifest.json` in the run's folder instead, or [deliver the files](deliver-exports.md) to where they are needed.

## If a run fails

The last complete set stays current. Fix the function and run it again. Until the first run succeeds, `resolve_export_manifest` raises `FileNotFoundError`.

| You see | Do this |
| --- | --- |
| `Missing export output: events.csv` | The function returned without writing a file named in `outputs`. |
| `KeyError: 'trino'` | Add the name to `resources=[...]` in the decorator. |
| `Export run ... already has different content` | A retry of the same run wrote other data than the first attempt. Start a new run. |

## Related

- [Deliver exports](deliver-exports.md) to send each set to a bucket, an SFTP server or a database.
- [`phlo.export` reference](../reference/python-api.md#phloexport) for every argument, retries and storage guarantees.
