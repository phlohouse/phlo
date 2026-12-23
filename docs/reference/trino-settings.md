# Trino limits and query log

Two options for a stack that uses Trino. Both are off until you add them to `phlo.yaml`. After a change, run `uv run phlo services init` and then `uv run phlo services restart`.

## Trino query guardrails

One very large query can take all of Trino's memory and stop your loads. These limits prevent that.

```yaml
trino:
  guardrails:
    query_max_run_time: 30m
    query_max_memory: 4GB
    query_max_memory_per_node: 512MB
```

| Key | Default | Meaning |
| --- | --- | --- |
| `query_max_run_time` | none | A query that runs longer fails with `EXCEEDED_TIME_LIMIT`. This includes your loads, so choose more than your slowest one takes. Write it as `90s`, `30m` or `2h`. |
| `query_max_memory` | Trino's | The most memory a query can use, such as `4GB`. |
| `query_max_memory_per_node` | `256MB` | The same, for each Trino server. It must fit in Trino's own memory, which is 1 GB, or Trino does not start. |
| `resource_groups` | none | Separate room for loads and for people. See below. |
| `pipeline_users` | `phlo-dagster`, `dagster` | The users who count as loads. |
| `preview` | none | Limits for the Query page. See below. |

To give Trino more memory, [replace `trino/jvm.config`](change-generated-files.md#replace-a-whole-file).

`phlo services init` checks the values and names the wrong one, for example `'30 minutes' is not a Trino duration`.

### Keep loads and people apart

```yaml
trino:
  guardrails:
    resource_groups:
      pipelines: {soft_memory_limit: 70%, hard_concurrency_limit: 4}
      interactive: {soft_memory_limit: 30%, hard_concurrency_limit: 2, max_queued: 20}
```

`pipelines` is for the users in `pipeline_users`. `interactive` is for everyone else, such as Superset and the Trino command line.

| Key | Default | Meaning |
| --- | --- | --- |
| `hard_concurrency_limit` | required | How many queries can run at once. |
| `soft_memory_limit` | `100%` | Above this share of the memory, new queries wait. |
| `max_queued` | `100` | How many queries can wait. |

If you set only one of the two, the other has no limits.

### Limit the Query page

Observatory's Query page and notebooks use a second, read-only Trino with its own limits. A query there can run for 20 seconds. To change that:

```yaml
trino:
  guardrails:
    preview:
      query_max_run_time: 60s
      query_max_memory: 512MB
```

For long queries in a notebook, raise the notebook's cell timeout too.

## Trino query audit log

This keeps a record of who ran which query.

```yaml
trino:
  audit_log: true
```

To delete old records, write `audit_log: {retention_days: 90}` instead. Without it, every record is kept.

Then look at the records:

```bash
uv run phlo audit queries
uv run phlo audit queries --user alice --since 7d
uv run phlo audit queries --status error --limit 20
uv run phlo audit queries --json
```

A small service, `trino-audit`, writes one line for each finished query to `.phlo/audit/trino/queries-YYYY-MM-DD.jsonl`. A line has the time, the user, the program they used, the SQL, the tables, how long it took, how much it read and wrote, and the error if it failed.

Know this before you rely on it:

- **It can miss queries.** Trino tries three times. A query that ends while `trino-audit` is down is not recorded. For a record that shows tampering, use [the API's audit](auth-and-access.md#record-who-did-what).
- Queries from the Query page and notebooks show Phlo's own user, `phlo_api_preview_<environment>`. `uv run phlo audit query` shows who asked.
- The SQL is stored as it was written, with any personal data in it. Only the owner of the project's files can open the folder.
- Any container in the stack can add a line, because the service asks for no password.

To stop, remove the key and run `phlo services init` and `phlo services restart`. The files stay until you delete them.
