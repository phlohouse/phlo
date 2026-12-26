# Run code when something happens

Phlo sends an event when a load starts, a check finishes, a table is published, and so on. A **hook** is a function of yours that Phlo calls with that event. Use one to write to another system, or to count something.

You may not need one. To be told about failures, [send alerts](../guides/send-alerts.md). To send logs and traces to a monitoring service, [add observability](../guides/add-observability.md).

## Write a hook

This hook prints a line whenever a table is published:

```python
from phlo.plugins.base import PluginMetadata
from phlo.plugins.hooks import HookFilter, HookPlugin, HookRegistration


class PublishNotice(HookPlugin):
    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(name="publish_notice", version="0.1.0", plugin_api=">=1.0,<2")

    def get_hooks(self) -> list[HookRegistration]:
        return [
            HookRegistration(
                hook_name="say_published",
                handler=self.say_published,
                filters=HookFilter(event_types={"publish.end"}),
            )
        ]

    def say_published(self, event) -> None:
        print(f"{event.asset_key}: {event.status}")
```

Put it in a package that Phlo can find, with this in the package's `pyproject.toml`:

```toml
[project.entry-points."phlo.plugins.hooks"]
publish_notice = "my_package.hooks:PublishNotice"
```

[Write a plugin](../guides/write-a-plugin.md) has every step, from an empty folder to an installed package.

## Which events there are

| Event type | When Phlo sends it | Fields to read |
| --- | --- | --- |
| `ingestion.start`, `ingestion.end` | A load starts or ends | `asset_key`, `table_name`, `partition_key`, `status`, `metrics`, `error` |
| `transform.start`, `transform.end` | A model starts or ends | `asset_key`, `status`, `metrics`, `error` |
| `quality.result` | A check finishes | `asset_key`, `check_name`, `passed`, `severity`, `metadata` |
| `publish.start`, `publish.end` | Tables are copied to where people read them | `asset_key`, `target_system`, `tables`, `status`, `metrics`, `error` |
| `lineage.edges` | Phlo learns what a table is built from | `edges`, `asset_keys` |
| `service.*`, such as `service.start` | A service starts or stops | `service_name`, `phase`, `status` |
| `schema_migration.*`, such as `schema_migration.applied` | `phlo migrate schema` changes a table's columns | `table_name`, `classification`, `changes`, `status` |
| `data_migration.*` | `phlo migrate` copies tables from another system | `migration_name`, `destination_table`, `rows_read`, `rows_written`, `status` |
| `run_evidence.observation` | A package reports what it did in a run | `observation_type`, `status`, `run_status`, `resources`, `metrics`, `error` |
| `telemetry.metric`, `telemetry.log` | A number or a message is recorded | `name`, `value`, `unit`, `level` |

Every event also has `event_type`, `event_id`, `timestamp`, `producer`, `tags` and `correlation`. `correlation` says which run, job and partition the event belongs to.

The classes are in `phlo.hooks`, for example `IngestionEvent` and `QualityResultEvent`.

## Choose which events you get

`HookFilter` takes three things. An event must match all that you give. Without a filter, the hook gets every event.

| Option | Matches |
| --- | --- |
| `event_types` | Any of these event types |
| `asset_keys` | Any of these assets |
| `tags` | All of these tags |

## Choose what happens when the hook fails

Set `failure_policy` on the `HookRegistration`:

| `FailurePolicy` | If your function raises an error |
| --- | --- |
| `LOG` (the default) | Phlo logs it and goes on |
| `IGNORE` | Phlo goes on and says nothing |
| `RAISE` | Phlo stops, and what sent the event fails |

`priority` decides the order when several hooks get the same event. The lowest number goes first. The default is 100.

A hook runs while the load or model waits, so keep it short.

`phlo try` runs models on a private copy of your tables. Hooks do not hear about those runs, so nobody gets an alert for one. If your hook only keeps a record, set `private_runs=True` to hear about them too.

## Add evidence to a run

This is for people who write a package that loads, builds or publishes tables.

[Evidence](../guides/collect-evidence.md) is the record of what each step of a run did. A [write, audit, publish](write-audit-publish.md) run is published only when every package that took part has sent its evidence.

- Set `evidence_provider` on each event that your package sends, to the name of your package's provider. An event without it counts for nobody.
- Say on each asset that your package builds that it will send evidence, with the tag from `phlo.run_evidence.declared.evidence_providers_tag(...)`.
- If your code writes on behalf of someone else's run, do it inside `phlo.run_evidence.evidence_scope(...)`.

[Decision 0125](../architecture/decisions/0125-wap-evidence-follows-the-run.md) has the reasons.
