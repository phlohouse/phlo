# Hooks and events

Phlo hooks provide an extension boundary for telemetry, alerts, lineage, metadata catalogues, and run evidence.

## Event types

The immutable event dataclasses are `ServiceLifecycleEvent`, `IngestionEvent`, `TransformEvent`, `PublishEvent`, `QualityResultEvent`, `LineageEvent`, `TelemetryEvent`, `SchemaMigrationEvent`, `DataMigrationEvent`, `RunEvidenceObservationEvent`, and `LogEvent`.

Every event inherits `HookEvent`, which carries `event_type`, `version`, `event_id`, `producer`, `timestamp`, `tags`, and `correlation`. `HookCorrelation` can carry request, trace, span, project, run, asset, job, partition, and check identifiers.

## Register a hook

Create a `HookRegistration` with a `hook_name`, handler, optional priority, optional `HookFilter`, and a `FailurePolicy`.

```python
from phlo.plugins.hooks import FailurePolicy, HookFilter, HookRegistration

registration = HookRegistration(
    hook_name="record-publish",
    handler=handle_publish,
    priority=100,
    filters=HookFilter(event_types={"publish.end"}),
    failure_policy=FailurePolicy.LOG,
)
```

`HookFilter` can match event types, asset keys, and tags. A plugin exposes registrations through the `HookProvider.get_hooks` protocol or by subclassing `HookPlugin`.

On the first event, the bus loads only the plugins registered under the `phlo.plugins.hooks` entry point group, so register hook plugins there. A plugin from another family that also implements `HookProvider` starts receiving events once its family is loaded.

## Dispatch order

`HookBus` sorts registrations by ascending priority. It breaks equal-priority ties by plugin name and hook name, which makes dispatch deterministic.

The default `LOG` policy records handler failures and continues with the remaining handlers. `IGNORE` also permits dispatch to continue. `RAISE` propagates the failure and stops dispatch.

## Package consumers

The alerting package consumes hook events through `AlertingHookPlugin`. The lineage package records lineage events. OpenMetadata translates metadata events. Phlo emits canonical logs, metrics, and operation events through `phlo-observe`, while `phlo-observe-plugin` translates domain hook events for its Observatory service. The optional `phlo-otel` package exports OpenTelemetry data.

The bus discovers core telemetry and run-evidence providers lazily, then discovers installed plugin providers through the hook entry point group. Install the package that owns the integration before expecting its handler to be registered.

## Run evidence providers

A package that contributes to an evidence profile (for example the WAP profile) sets `evidence_provider` on the hook events and observations it emits, using the provider name of its own contribution. The run-evidence recorder files each stage under that provider. Events without one are kept under `hook` and satisfy no contribution.

Its asset decorator also declares the provider on the assets it builds with `phlo.run_evidence.declared.evidence_providers_tag(...)`, which adds a `phlo/evidence.<provider>: declared` tag. WAP promotion requires the contributions of the providers a run's assets declared or its evidence shows, plus the orchestrator's and the publishing catalogue's ([ADR 0125](../architecture/decisions/0125-wap-evidence-follows-the-run.md)). Code that writes on behalf of a run, such as a table store, reports to it inside `phlo.run_evidence.evidence_scope(...)`.

## Class reference

See [Plugin API](plugin-api.md) for the plugin entry points, service definitions, and extension interfaces.
