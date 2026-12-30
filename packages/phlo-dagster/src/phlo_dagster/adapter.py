"""Dagster orchestrator adapter for phlo capability specs.

This module provides the core translation layer between phlo's capability-based
architecture and Dagster's asset-centric execution model. It converts capability
specifications (AssetSpec, AssetCheckSpec, ResourceSpec) into Dagster definitions.

Translation Mapping:
    - AssetSpec → @asset decorated functions
    - AssetCheckSpec → @asset_check decorated functions
    - ResourceSpec → Dagster ResourceDefinition
    - Partitions → Dagster PartitionsDefinition
    - Cron schedules → Dagster AutomationCondition
    - Freshness windows → Dagster FreshnessPolicy

Key Components:
    - DagsterOrchestratorAdapter: Main adapter implementing OrchestratorAdapterPlugin
    - DagsterRuntime: Runtime context wrapper providing Dagster integration
    - Metadata conversion helpers for Dagster-compatible types

Dagster Integration Points:
    - AssetExecutionContext: Wrapped to provide phlo RuntimeContext interface
    - MaterializeResult/CheckResult: Converted to Dagster result types
    - Retry policies and op tags from spec configuration
    - Dependencies mapped to AssetKey relationships

Example:
    Adapter instantiation::

        from phlo_dagster.adapter import DagsterOrchestratorAdapter
        from phlo.application.discovery import discover_capabilities

        # Discover capabilities from user code
        discover_capabilities()

        # Build Dagster definitions
        adapter = DagsterOrchestratorAdapter()
        defs = adapter.build_definitions(
            assets=registry.list("asset"),
            checks=registry.list("check"),
            resources=registry.list("resource"),
        )

"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from graphlib import TopologicalSorter
from hashlib import sha256
from typing import TYPE_CHECKING, Any

import dagster as dg
import phlo.telemetry as phlo_observe
from phlo._correlation import resolve_project_identity
from phlo.capabilities.full_refresh import is_full_refresh
from phlo.capabilities.refs import is_try_ref, is_wap_ref
from phlo.capabilities.runtime import (
    DataInterval,
    RuntimeContext,
    RuntimeRouting,
    attempt_from_tags,
    capability_overrides_from_tags,
    configured_project_id,
    runtime_ref_from_tags,
)
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    EvidenceProfileContributionSpec,
    MaterializeResult,
    OrchestratorLauncherSpec,
    ResourceSpec,
    RunGroupResult,
    RunGroupSpec,
)
from phlo.config.project import project_timezone
from phlo.exceptions import PhloConfigError
from phlo.hooks.step_try import step_try_scope
from phlo.load_sizes import note_load
from phlo.logging import get_logger, setup_logging
from phlo.orchestrators.execution import (
    NonRetryableRunError,
    failure_detail,
    measured_work,
    refuse_unapproved_publish,
    run_asset_function,
    run_group_function,
    verify_isolated_write,
    verify_private_run,
)
from phlo.orchestrators.partition_keys import DAILY_START_DATE, partition_timezone
from phlo.orchestrators.turned_off import still_on
from phlo.orchestrators.wap.launch import bind_wap_audit
from phlo.plugins.base import OrchestratorAdapterPlugin, PluginMetadata
from phlo.runs.capture import capture_user_output, describe_error

from phlo_dagster.asset_diagnostics import raise_duplicate_asset_specs_if_present
from phlo_dagster.asset_keys import (
    CRON_METADATA,
    FRESHNESS_METADATA,
    asset_key_from_string,
)
from phlo_dagster.private_run import ASSET_ERRORS_METADATA, run_privately

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import HeldProject, PrivateRunResult
    from phlo.capabilities.load_history import AssetLoad

logger = get_logger(__name__)

# Runs the on_cron automation conditions of assets that declare a cron.
CRON_SENSOR_NAME = "phlo_cron_automation_sensor"


def _metadata_value(value: Any) -> dg.MetadataValue:
    """Convert a Python value into a Dagster metadata value."""
    if isinstance(value, dg.MetadataValue):
        return value
    if isinstance(value, dg.TableSchema):
        return dg.MetadataValue.table_schema(value)
    if isinstance(value, bool):
        return dg.MetadataValue.bool(value)
    if isinstance(value, int):
        return dg.MetadataValue.int(value)
    if isinstance(value, float):
        return dg.MetadataValue.float(value)
    if isinstance(value, str):
        return dg.MetadataValue.text(value)
    try:
        return dg.MetadataValue.json(value)
    except TypeError:
        return dg.MetadataValue.text(repr(value))


def _convert_metadata(metadata: dict[str, Any]) -> dict[str, dg.MetadataValue]:
    """Normalize metadata keys and values for Dagster materializations."""
    converted: dict[str, dg.MetadataValue] = {}
    for key, value in metadata.items():
        if key == "phlo/column_schema" and isinstance(value, list):
            columns: list[dg.TableColumn] = []
            for column in value:
                if not isinstance(column, dict):
                    continue
                columns.append(
                    dg.TableColumn(
                        name=str(column.get("name", "")),
                        type=str(column.get("type", "")),
                        description=str(column.get("description", "")),
                    )
                )
            if columns:
                converted["dagster/column_schema"] = _metadata_value(
                    dg.TableSchema(columns=columns)
                )
            continue
        converted[key] = _metadata_value(value)
    return converted


def _severity_from_string(value: str | None) -> dg.AssetCheckSeverity | None:
    """Map a string severity label to a Dagster severity, or ``None`` if unrecognized."""
    if not value:
        return None
    # Dagster has no INFO severity; informational checks surface as WARN.
    normalized = value.strip().lower()
    if normalized in {"info", "informational"}:
        return dg.AssetCheckSeverity.WARN
    if normalized in {"warn", "warning"}:
        return dg.AssetCheckSeverity.WARN
    if normalized in {"error", "critical"}:
        return dg.AssetCheckSeverity.ERROR
    return None


@dataclass(frozen=True)
class DagsterRuntime(RuntimeContext):
    """Runtime context wrapper around ``dagster.AssetExecutionContext``."""

    context: dg.AssetExecutionContext
    asset_capability_overrides: dict[str, str] = field(default_factory=dict)
    asset_key_override: str | None = None
    group_execution: bool = False

    @property
    def run_id(self) -> str | None:
        """Return the current Dagster run identifier when available."""
        return self.context.run.run_id

    @property
    def partition_key(self) -> str | None:
        """Return the active partition key for partitioned assets.

        An unpartitioned asset in a partitioned run (a dbt seed next to daily
        models) has no partition of its own, although the run carries one.
        """
        if not self.context.has_partition_key:
            return None
        assets_def = getattr(self.context, "assets_def", None)
        if assets_def is not None and getattr(assets_def, "partitions_def", None) is None:
            return None
        return self.context.partition_key

    @property
    def data_interval(self) -> DataInterval | None:
        """Translate Dagster's calendar window, including timezone/DST rules."""
        if not self.context.has_partition_key:
            return None
        partitions = getattr(getattr(self.context, "assets_def", None), "partitions_def", None)
        if not isinstance(partitions, dg.TimeWindowPartitionsDefinition):
            return None
        window = self.context.partition_time_window
        return DataInterval(start=window.start, end=window.end)

    @property
    def asset_key(self) -> str | None:
        """Return the active asset key, or no key for a provider group invocation."""
        if self.group_execution:
            return None
        return (
            self.asset_key_override
            if self.asset_key_override is not None
            else self.context.asset_key.to_user_string()
        )

    @property
    def job_name(self) -> str:
        """Return the active Dagster job name."""
        return self.context.job_name

    @property
    def tags(self) -> dict[str, str]:
        """Return run tags from the best available context attribute."""
        direct_tags = getattr(self.context, "tags", None)
        if isinstance(direct_tags, Mapping):
            return {str(key): str(value) for key, value in direct_tags.items()}

        run = getattr(self.context, "run", None)
        run_level_tags = getattr(run, "tags", None) if run is not None else None
        if isinstance(run_level_tags, Mapping):
            return {str(key): str(value) for key, value in run_level_tags.items()}

        return {}

    @property
    def logger(self) -> Any:
        """Expose Dagster logger for capability runtime hooks."""
        return self.context.log

    @property
    def resources(self) -> dict[str, Any]:
        """Return resources as a plain mapping for runtime consumers."""
        resources = getattr(self.context, "resources", None)
        if resources is None:
            return {}
        if isinstance(resources, dict):
            return dict(resources)
        if hasattr(resources, "_asdict"):
            return dict(resources._asdict())
        if hasattr(resources, "__dict__"):
            return {
                name: value for name, value in vars(resources).items() if not name.startswith("_")
            }
        resource_map: dict[str, Any] = {}
        for name in dir(resources):
            if name.startswith("_"):
                continue
            try:
                value = getattr(resources, name)
            except Exception:
                continue
            if callable(value):
                continue
            resource_map[name] = value
        return resource_map

    def _step_retry_number(self) -> int:
        """How many times the orchestrator has retried this step in this run."""
        try:
            number = self.context.retry_number
        except Exception:  # noqa: BLE001  # reason: contexts without a step have no retry count
            return 0
        return (
            number if isinstance(number, int) and not isinstance(number, bool) and number > 0 else 0
        )

    @property
    def routing(self) -> RuntimeRouting:
        """Return canonical runtime routing information."""
        tags = self.tags
        feature_flags = {
            key.removeprefix("feature/"): value
            for key, value in tags.items()
            if key.startswith("feature/")
        }
        capability_overrides = capability_overrides_from_tags(tags)
        attempt, attempt_error = attempt_from_tags(tags)
        if "phlo/attempt" not in tags:
            # Retries of a step inside one run are attempts too; without this
            # every retry would repeat attempt 1 and its evidence would clash.
            attempt = self._step_retry_number() + 1
        project = resolve_project_identity(tags, configured_project_id())
        for capability_type, provider_name in self.asset_capability_overrides.items():
            capability_overrides.setdefault(capability_type, provider_name)
        mode = tags.get("phlo/interval_mode", "scheduled")
        if mode not in ("scheduled", "replay"):
            raise ValueError("Interval mode must be 'scheduled' or 'replay'")
        return RuntimeRouting(
            environment=tags.get("environment") or tags.get("env"),
            ref=runtime_ref_from_tags(tags),
            partition_key=self.partition_key,
            run_id=(
                tags.get("phlo/run_id")
                or getattr(self.context.run, "root_run_id", None)
                or self.run_id
            ),
            project_id=project.project_id,
            project_error=project.error,
            attempt=attempt,
            attempt_error=attempt_error,
            resources=self.resources,
            feature_flags=feature_flags,
            capability_overrides=capability_overrides,
            data_interval=self.data_interval,
            interval_mode="replay"
            if "dagster/backfill" in tags or mode == "replay"
            else "scheduled",
        )

    def get_resource(self, name: str) -> Any:
        """Return a named Dagster resource from execution context."""
        return getattr(self.context.resources, name)


# Answers a deploy's questions where runs execute; never imported on this side.
_CODE_DEPLOY = "phlo_dagster.code_deploy"


class DagsterOrchestratorAdapter(OrchestratorAdapterPlugin):
    def get_evidence_profile_contributions(self) -> list[EvidenceProfileContributionSpec]:
        """Declare this provider's blessed run-evidence contribution."""
        from phlo.run_evidence.profiles import EvidenceProfileContribution
        from phlo.run_evidence.reconciliation import RequiredEvidenceRecord

        # The orchestrator vouches for how the run ended; lineage is reported
        # by the providers that know it (dlt, dbt), never by Dagster, so a
        # Dagster lineage stage could never be satisfied.
        contribution = EvidenceProfileContribution(
            contribution_id="dagster.terminal",
            provider="dagster",
            profile_id="wap",
            profile_version="1",
            required_records=(RequiredEvidenceRecord(family="resource", minimum=1),),
            requires_terminal_event=True,
        )
        return [EvidenceProfileContributionSpec(name="dagster.terminal", provider=contribution)]

    """Translate capability specs into Dagster definitions."""

    def code_location(self) -> str:
        """The workspace's code location (``phlo_dagster.framework.definitions``)."""
        return "phlo_dagster.framework.definitions"

    def looks_after_tables(self) -> bool:
        """Its sensors do: for incidents, maintenance and alerts."""
        return True

    def get_orchestrator_launchers(self) -> list[OrchestratorLauncherSpec]:
        """Expose Dagster as the ``orchestrator_launcher`` capability."""
        from phlo_dagster.launcher import get_orchestrator_launchers

        return get_orchestrator_launchers()

    def exec_service_name(self) -> str | None:
        """Return the service container used for orchestrator-scoped CLI execution."""
        return "dagster"

    def reload_command(self) -> list[str]:
        """Have the code server load the project's files again (``CodeReloadOrchestrator``)."""
        return ["python", "-m", "phlo_dagster.reload_code"]

    def list_loads(self) -> list[AssetLoad]:
        """The newest materialization of every asset and partition (``LoadHistory``)."""
        from phlo_dagster.load_history import list_loads

        return list_loads()

    def accept_loads(self, loads: Sequence[AssetLoad]) -> int:
        """Record another orchestrator's loads without running anything (``LoadHistory``)."""
        from phlo_dagster.load_history import accept_loads

        return accept_loads(loads)

    def run_ref_tag_services(self) -> frozenset[str]:
        """The generated run coordinator (daemon) keeps each run's ``phlo/ref`` tag."""
        return frozenset({"dagster", "dagster-daemon"})

    def load_user_pipelines(self) -> None:
        """Import the project's pipeline modules so their decorators register specs."""
        from importlib import import_module

        # Resolved by name: framework.discovery imports this adapter through
        # framework.assembly, so a static import would close an import cycle.
        discovery = import_module("phlo_dagster.framework.discovery")
        discovery.discover_user_pipelines(
            discovery.get_domains_path_from_config(), clear_registries=True
        )

    def services_starting_runs(self) -> Sequence[str]:
        """The daemon, which takes runs from the queue and ticks schedules and sensors."""
        return ("dagster-daemon",)

    def hold_runs(self, project: HeldProject) -> Sequence[str]:
        """Hold new runs and name those still going (``CodeDeployOrchestrator``)."""
        return project.ask(_CODE_DEPLOY, "running")["running"]

    def release_runs(self, project: HeldProject) -> None:
        """Nothing: the daemon takes runs from the queue again once it is started."""
        return

    def loaded_assets(self, project: HeldProject) -> int:
        """Load the project as Dagster does (``CodeDeployOrchestrator``)."""
        return project.ask(_CODE_DEPLOY, "load")["assets"]

    def run_privately(
        self, assets: Sequence[str], *, ref: str, partition: str | None = None
    ) -> PrivateRunResult:
        """Run ``assets`` on ``ref`` in a Dagster instance of their own."""
        return run_privately(assets, ref=ref, partition=partition)

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata used by capability discovery."""
        return PluginMetadata(
            name="dagster",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Dagster orchestrator adapter for phlo capability specs",
        )

    def build_definitions(
        self,
        *,
        assets: Iterable[AssetSpec],
        checks: Iterable[AssetCheckSpec],
        resources: Iterable[ResourceSpec],
    ) -> dg.Definitions:
        """Build Dagster definitions from asset, check, and resource capability specs."""
        assets_list = list(assets)
        checks_list = list(checks)
        resources_list = list(resources)
        logger.info(
            "dagster_adapter_build_definitions_started",
            asset_spec_count=len(assets_list),
            check_spec_count=len(checks_list),
            resource_spec_count=len(resources_list),
        )
        raise_duplicate_asset_specs_if_present(assets_list)

        resources_map: dict[str, Any] = {}
        for resource in resources_list:
            value = resource.resource
            if isinstance(value, dg.ResourceDefinition):
                resources_map[resource.name] = value
            else:
                resources_map[resource.name] = dg.ResourceDefinition.hardcoded_resource(value)

        from phlo.orchestrators.grouping import group_asset_specs

        same_schedule = _same_schedule(assets_list)
        asset_defs = []
        for members in group_asset_specs(assets_list):
            run = members[0].run
            assert run is not None
            asset_defs.append(
                _build_group(run.group, members)
                if len(members) > 1 and run.group is not None
                else self._build_asset(members[0], same_schedule.get(members[0].key, ()))
            )
        check_defs = [self._build_check(check) for check in checks_list if check.fn is not None]

        logger.info(
            "dagster_adapter_build_definitions_completed",
            asset_definition_count=len(asset_defs),
            check_definition_count=len(check_defs),
            resource_definition_count=len(resources_map),
        )

        # Dagster evaluates automation conditions only while an automation
        # condition sensor runs, and its default sensor starts stopped. Without
        # this sensor a declared ``cron`` would never launch a run. Under WAP a
        # run needs a launch prepared before Dagster starts it, so cron assets
        # get WAP schedules and watch sensors that prepare and submit it
        # themselves (phlo_dagster.wap_schedules). Isolated writes need launch
        # tags only ``phlo run`` prepares, so they launch from there.
        from phlo.infrastructure import load_wap_config

        wap_enabled = load_wap_config().enabled
        unattended = [spec for spec in assets_list if spec.run and spec.run.isolated_write is None]
        sensors: list[dg.SensorDefinition] = []
        schedules: list[dg.ScheduleDefinition] = []
        cron_specs = [spec for spec in unattended if spec.run and spec.run.cron]
        if wap_enabled:
            schedules = _wap_cron_schedules(cron_specs, assets_list)
        elif cron_specs:
            sensors.append(
                dg.AutomationConditionSensorDefinition(
                    CRON_SENSOR_NAME,
                    target=dg.AssetSelection.assets(
                        *(asset_key_from_string(spec.key) for spec in cron_specs)
                    ),
                    default_status=dg.DefaultSensorStatus.RUNNING,
                )
            )
            from phlo_dagster.catch_up import build_catch_up_sensor

            by_cron: dict[str, list[AssetSpec]] = {}
            for spec in cron_specs:
                assert spec.run is not None and spec.run.cron is not None
                by_cron.setdefault(spec.run.cron, []).append(spec)
            catch_up = build_catch_up_sensor(by_cron, assets_list)
            if catch_up is not None:
                sensors.append(catch_up)
        # A watched asset starts a run when its source changes.
        sensors.extend(
            _build_watch_sensor(
                spec, wap=wap_enabled, specs={item.key: item for item in assets_list}
            )
            for spec in unattended
            if spec.run and spec.run.watch
        )
        # Under WAP the sensor also starts launches the API queued (Observatory
        # Materialize and Backfill), so it runs even without cron or watch.
        if wap_enabled:
            from phlo_dagster.wap_schedules import build_wap_queued_launch_sensor

            sensors.append(build_wap_queued_launch_sensor())

        return dg.Definitions(
            assets=asset_defs,
            asset_checks=check_defs,
            resources=resources_map,
            sensors=sensors or None,
            schedules=schedules or None,
        )

    def _build_asset(
        self, spec: AssetSpec, same_schedule: Collection[str] = ()
    ) -> dg.AssetsDefinition:
        """Create a Dagster asset definition from a capability asset spec."""
        # Declarative checks (no callable) attach to the asset as check specs;
        # checks with a fn become standalone definitions via _build_check.
        check_specs = [
            dg.AssetCheckSpec(
                name=check.name,
                asset=asset_key_from_string(check.asset_key),
                blocking=check.blocking,
                description=check.description,
            )
            for check in spec.checks
            if check.fn is None
        ]

        policies = _asset_policies(spec, same_schedule)

        asset_key = asset_key_from_string(spec.key)
        deps = [asset_key_from_string(dep) for dep in spec.deps]
        required_resources = set(spec.resources)
        asset_metadata = _definition_metadata(spec)

        name = asset_key.path[-1]
        key_prefix = asset_key.path[:-1] or None

        @dg.asset(
            name=name,
            key_prefix=key_prefix,
            group_name=spec.group,
            description=spec.description,
            kinds=spec.kinds,
            tags=spec.tags,
            metadata=asset_metadata,
            deps=deps,
            check_specs=check_specs or None,
            required_resource_keys=required_resources or None,
            **policies,
        )
        def _asset_fn(context) -> Iterable[Any]:
            # No docstring: Dagster would show it as the description of a table that has none.
            _may_still_run(context, [spec])
            yield from _execute_asset(context, spec)

        return _asset_fn

    def _build_check(self, spec: AssetCheckSpec) -> dg.AssetChecksDefinition:
        """Create a Dagster asset check definition from a capability check spec."""
        asset_key = asset_key_from_string(spec.asset_key)
        # A failing non-blocking check must surface as WARN so the WAP
        # promotion sensor treats it as warning evidence instead of gating.
        fallback = dg.AssetCheckSeverity.ERROR if spec.blocking else dg.AssetCheckSeverity.WARN
        default_severity = _severity_from_string(spec.severity) or fallback

        @dg.asset_check(
            name=spec.name,
            asset=asset_key,
            blocking=spec.blocking,
            description=spec.description,
        )
        def _check_fn(context) -> dg.AssetCheckResult:
            """Execute capability check logic and return the Dagster check result."""
            setup_logging(force=True)
            runtime = DagsterRuntime(context)
            # Bind the physical run id so quality.result events emitted by
            # check providers (e.g. pandera) inside the fn carry this attempt's
            # observer run correlation via the hook-plugin translation.
            with (
                phlo_observe.dagster_run_scope(context, asset_key=spec.asset_key),
                phlo_observe.dagster_step(context),
            ):
                with bind_wap_audit(context.run) as candidate_metadata:
                    result = spec.fn(runtime) if spec.fn else None
                result_severity = (
                    _severity_from_string(result.severity) if result is not None else None
                )
                severity = result_severity or default_severity
                check_passed = result.passed if result is not None else True
                # Emit inside the step scope so quality.check joins the
                # check step's trace and inherits run/asset correlation.
                # The spec/result severity describes the failure; a passed
                # check is informational unless it carries its own severity.
                phlo_observe.emit_asset_check(
                    context,
                    check_name=result.check_name if result is not None else spec.name,
                    passed=check_passed,
                    severity=(
                        result_severity.name.lower()
                        if result_severity is not None
                        else ("info" if check_passed else severity.name.lower())
                    ),
                    asset_key=spec.asset_key,
                )
            if result is None:
                return dg.AssetCheckResult(
                    passed=True,
                    check_name=spec.name,
                    asset_key=asset_key,
                    metadata=_convert_metadata(candidate_metadata),
                )
            metadata = _convert_metadata({**result.metadata, **candidate_metadata})
            return dg.AssetCheckResult(
                passed=result.passed,
                check_name=result.check_name,
                asset_key=asset_key,
                metadata=metadata,
                severity=severity,
            )

        return _check_fn


def _on_cron(cron: str, same_schedule: Collection[str]) -> dg.AutomationCondition:
    """Run at every tick, once what the asset reads and the same tick loads is there.

    Dagster's own ``on_cron`` waits until everything that the asset reads was
    loaded since the tick. A table that has another schedule, or none, keeps the
    asset from ever running, and so does each old day of a table with partitions.
    """
    condition = dg.AutomationCondition
    zone = project_timezone().key
    due = condition.in_latest_time_window() & (
        condition.cron_tick_passed(cron, zone).since_last_handled()
    )
    label = f"on_cron({cron}, {zone})"
    if not same_schedule:
        return due.with_label(label)
    loaded = (
        condition.newly_updated().since(condition.cron_tick_passed(cron, zone))
        | condition.will_be_requested()
        | ~condition.in_latest_time_window()
    )
    waits_for = dg.AssetSelection.assets(*map(asset_key_from_string, sorted(same_schedule)))
    return (due & condition.all_deps_match(loaded).allow(waits_for)).with_label(label)


def _same_schedule(assets: Sequence[AssetSpec]) -> dict[str, set[str]]:
    """For each asset with a cron, the assets that it reads and that have the same one."""
    crons = {
        spec.key: spec.run.cron
        for spec in assets
        if spec.run and spec.run.cron and spec.run.isolated_write is None
    }
    return {
        spec.key: {dep for dep in spec.deps if crons.get(dep) == crons[spec.key]} - {spec.key}
        for spec in assets
        if spec.key in crons
    }


def _asset_policies(spec: AssetSpec, same_schedule: Collection[str] = ()) -> dict[str, Any]:
    """Translate partition and execution policies before constructing the asset.

    ``same_schedule`` names the assets that it reads and that run at the same times.
    """
    partitions_def = None
    if spec.partitions and spec.partitions.kind == "daily":
        start = spec.partitions.start_date
        partitions_def = dg.DailyPartitionsDefinition(
            start_date=start.isoformat() if start else DAILY_START_DATE,
            timezone=partition_timezone(spec.partitions).key,
        )

    op_tags: dict[str, str] = {}
    if spec.run and spec.run.max_runtime_seconds:
        op_tags["dagster/max_runtime"] = str(spec.run.max_runtime_seconds)

    retry_policy = None
    if spec.run and spec.run.max_retries:
        retry_policy = dg.RetryPolicy(
            max_retries=spec.run.max_retries,
            delay=30 if spec.run.retry_delay_seconds is None else spec.run.retry_delay_seconds,
        )

    automation_condition = None
    if spec.run and spec.run.cron:
        from phlo.infrastructure import load_wap_config

        # Under WAP the cron belongs to the asset's WAP schedule: any automation
        # sensor (the project's included) would start runs no launch prepared.
        if not load_wap_config().enabled:
            automation_condition = _on_cron(spec.run.cron, same_schedule)

    return {
        "partitions_def": partitions_def,
        "op_tags": op_tags or None,
        "retry_policy": retry_policy,
        "automation_condition": automation_condition,
        "freshness_policy": _freshness_policy(spec),
    }


def _definition_metadata(spec: AssetSpec) -> dict[str, dg.MetadataValue] | None:
    """What the asset declares, and by when it should load, which ``phlo status`` goes by."""
    metadata = dict(spec.metadata or {})
    if spec.run is not None and spec.run.freshness_hours:
        metadata[FRESHNESS_METADATA] = list(spec.run.freshness_hours)
    if spec.run is not None and spec.run.cron and spec.run.isolated_write is None:
        metadata[CRON_METADATA] = spec.run.cron
    return _convert_metadata(metadata) if metadata else None


def _freshness_policy(spec: AssetSpec) -> dg.FreshnessPolicy | None:
    if spec.run is None or not spec.run.freshness_hours:
        return None
    warn, fail = spec.run.freshness_hours
    return dg.FreshnessPolicy.time_window(
        fail_window=timedelta(hours=fail),
        # Dagster refuses a warning that comes no earlier than the failure.
        warn_window=timedelta(hours=warn) if warn < fail else None,
    )


def _watch_sensor_name(key: str) -> str:
    """Return a Dagster-safe sensor name for one watched asset."""
    safe = "".join(char if char.isalnum() or char == "_" else "_" for char in key)
    return f"phlo_watch_{safe}"


def _shared_partitioning(
    members: list[tuple[dg.AssetKey, Any]],
) -> list[tuple[Any, list[dg.AssetKey], list[dg.AssetKey]]]:
    """Split assets into WAP runs: (partitions_def, all keys, partitioned keys).

    Unpartitioned assets join the run of the one partitioning they sit with,
    as Dagster runs them without WAP. Only assets with different
    partitionings, which one partition key cannot serve, need separate runs;
    unpartitioned ones then run on their own.
    """
    definitions: list[Any] = []
    for _, partitions_def in members:
        if partitions_def is not None and partitions_def not in definitions:
            definitions.append(partitions_def)
    unpartitioned = [key for key, partitions_def in members if partitions_def is None]
    runs = [
        (
            definition,
            keys := [key for key, partitions_def in members if partitions_def == definition],
            keys,
        )
        for definition in definitions
    ]
    if len(runs) == 1:
        definition, _, partitioned = runs[0]
        return [(definition, [key for key, _ in members], partitioned)]
    return runs + ([(None, unpartitioned, [])] if unpartitioned else [])


def _wap_cron_schedules(
    specs: list[AssetSpec], assets: Sequence[AssetSpec]
) -> list[dg.ScheduleDefinition]:
    """One WAP schedule per cron, launching its assets as one run.

    Assets on the same cron refresh together, so their tick publishes as one
    commit: partitioned assets build the latest partition and unpartitioned
    ones are rebuilt whole. Only assets with different partitionings on one
    cron cannot share a run and get a schedule each.
    """
    from phlo_dagster.wap_schedules import build_wap_cron_schedule

    by_cron: dict[str, list[tuple[dg.AssetKey, Any]]] = {}
    by_key = {asset_key_from_string(spec.key): spec for spec in specs}
    for spec in specs:
        assert spec.run is not None and spec.run.cron is not None
        by_cron.setdefault(spec.run.cron, []).append(
            (asset_key_from_string(spec.key), _asset_policies(spec)["partitions_def"])
        )
    return [
        build_wap_cron_schedule(
            cron, keys, partitions_def, partitioned, [by_key[key] for key in partitioned], assets
        )
        for cron, members in by_cron.items()
        for partitions_def, keys, partitioned in _shared_partitioning(members)
    ]


def _build_watch_sensor(
    spec: AssetSpec, *, wap: bool = False, specs: dict[str, AssetSpec] | None = None
) -> dg.SensorDefinition:
    """Start a run of a watched asset whenever its source reports new changes.

    Under WAP the sensor prepares and submits a WAP launch per change instead
    of requesting a run Dagster would start unprepared. Partitioned assets in
    the run build the latest partition when the change is seen; ``specs``
    (every asset spec by key) says which of ``with_assets`` are partitioned.
    """
    assert spec.run is not None and spec.run.watch is not None
    watch = spec.run.watch
    by_key = {**(specs or {}), spec.key: spec}
    selection = [asset_key_from_string(key) for key in (spec.key, *watch.with_assets)]
    members = [
        (
            asset_key_from_string(key),
            _asset_policies(by_key[key])["partitions_def"] if key in by_key else None,
        )
        for key in (spec.key, *watch.with_assets)
    ]
    runs = _shared_partitioning(members)
    if len(runs) > 1:
        raise PhloConfigError(
            message=f"{spec.key} watches assets with different partitionings; "
            "one run cannot build them together.",
            suggestions=["Give the watched asset's with_assets one partitioning."],
        )
    partitions_def, _, partitioned = runs[0]
    name = _watch_sensor_name(spec.key)

    def latest_partition() -> str | None:
        if not partitioned:
            return None
        from phlo_dagster.wap_schedules import _latest_partition

        return _latest_partition(partitions_def, datetime.now(UTC))

    def request_run(context: dg.SensorEvaluationContext):
        change_key = watch.fn()
        if change_key is None:
            return dg.SkipReason("No changes since the last run.")
        partition = latest_partition()
        if partitioned and partition is None:
            return dg.SkipReason("No partition exists yet.")
        context.log.info(f"{spec.key}: source changed ({change_key})")
        return dg.RunRequest(
            run_key=f"{spec.key}:{change_key}",
            asset_selection=selection,
            partition_key=partition,
            tags={"phlo/trigger": "watch"},
        )

    if wap:
        from phlo_dagster.wap_schedules import wap_watch_evaluation

        evaluate = wap_watch_evaluation(
            name,
            watch.fn,
            sorted(key.to_user_string() for key in selection),
            partitions_def,
            sorted(key.to_user_string() for key in partitioned),
        )
    else:
        evaluate = request_run

    @dg.sensor(
        name=name,
        asset_selection=selection,
        minimum_interval_seconds=watch.interval_seconds,
        default_status=dg.DefaultSensorStatus.RUNNING,
        description=f"Runs {spec.key} when its source changes.",
    )
    def watch_sensor(context: dg.SensorEvaluationContext):
        return evaluate(context)

    return watch_sensor


def _build_group(group: RunGroupSpec, members: list[AssetSpec]) -> dg.AssetsDefinition:
    """Translate a provider group into a subsettable step with per-asset results."""
    keys = {spec.key for spec in members}
    specs = [
        dg.AssetSpec(
            key=asset_key_from_string(spec.key),
            deps=[asset_key_from_string(dep) for dep in spec.deps],
            description=spec.description,
            group_name=spec.group,
            kinds=spec.kinds,
            tags=spec.tags,
            metadata=_definition_metadata(spec),
            skippable=True,
            freshness_policy=_freshness_policy(spec),
        )
        for spec in members
    ]
    checks = [
        dg.AssetCheckSpec(
            name=check.name,
            asset=asset_key_from_string(check.asset_key),
            blocking=check.blocking,
            description=check.description,
        )
        for spec in members
        for check in spec.checks
        if check.fn is None
    ]
    suffix = sha256("\n".join(sorted(keys)).encode()).hexdigest()[:10]

    @dg.multi_asset(
        name=f"phlo_group_{group.name}_{suffix}",
        specs=specs,
        check_specs=checks,
        can_subset=True,
        partitions_def=_asset_policies(members[0])["partitions_def"],
        required_resource_keys=members[0].resources,
    )
    def execute(context):
        if any(
            check.asset_key not in context.selected_asset_keys
            for check in context.selected_asset_check_keys
        ):
            raise dg.Failure(
                "Select each check's asset too; attached checks execute with their asset"
            )
        selected = {
            spec.key: spec
            for spec in members
            if asset_key_from_string(spec.key) in context.selected_asset_keys
        }
        selected = {spec.key: spec for spec in _may_still_run(context, list(selected.values()))}
        runtimes = {key: _asset_runtime(context, spec) for key, spec in selected.items()}
        runtime = replace(next(iter(runtimes.values())), group_execution=True)
        graph = {key: set(spec.deps) & selected.keys() for key, spec in selected.items()}
        ordered = tuple(TopologicalSorter(graph).static_order())
        individual = any(is_full_refresh(runtime.tags, key) for key in selected)
        result = RunGroupResult({})
        if not individual:
            with phlo_observe.dagster_run_scope(context):
                result = run_group_function(group, runtime, frozenset(selected))
        if result.outcomes.keys() - selected.keys():
            raise dg.Failure("Run group returned outcomes for unselected assets")
        failures: dict[str, str] = {}
        blocked = set()
        for key in ordered:
            if individual and graph[key] & blocked:
                blocked.add(key)
                continue
            if not individual and key not in result.outcomes:
                continue
            try:
                yield from _execute_asset(
                    context,
                    selected[key],
                    runtime=runtimes[key],
                    run_results=None if individual else result.outcomes[key],
                )
            except Exception as error:
                blocked.add(key)
                failures[key] = str(error)
        reasons = [f"{key}: {error}" for key, error in failures.items()]
        if result.error:
            reasons.append(result.error)
        if reasons:
            raise dg.Failure("; ".join(reasons), metadata={ASSET_ERRORS_METADATA: failures})

    return execute


def _verify_isolated_write(runtime: DagsterRuntime, spec: AssetSpec) -> bool:
    """Validate the source-owned contract before bypassing promotion-only WAP checks."""
    return verify_isolated_write(spec, runtime.tags)


def _may_still_run(context: Any, members: list[AssetSpec]) -> list[AssetSpec]:
    """The assets that nobody has turned off. A private copy may have them all."""
    if is_try_ref(runtime_ref_from_tags(context.run.tags)):
        return members
    try:
        return still_on(members)
    except PhloConfigError as refused:
        raise dg.Failure(description=str(refused), allow_retries=False) from refused


def _asset_runtime(context: dg.AssetExecutionContext, spec: AssetSpec) -> DagsterRuntime:
    """Validate asset-specific routing and WAP before any provider execution."""
    # Dagster's multiprocess worker replaces root handlers after module
    # import. Reattach phlo's router in the worker so provider and user
    # logs join the canonical run history instead of remaining only in
    # Dagster's local event log.
    setup_logging(force=True)
    runtime = DagsterRuntime(
        context,
        asset_capability_overrides=dict(spec.capability_overrides),
        asset_key_override=spec.key,
    )
    from phlo.infrastructure import load_wap_config

    try:
        if verify_private_run(spec, runtime_ref_from_tags(runtime.tags)):
            return runtime
    except PhloConfigError as refused:
        raise dg.Failure(description=str(refused), allow_retries=False) from refused

    isolated = _verify_isolated_write(runtime, spec)
    staged = not isolated and bool(
        load_wap_config().enabled
        or runtime.tags.get("phlo/wap_branch")
        or is_wap_ref(runtime.tags.get("phlo/ref"))
    )
    if staged:
        from phlo.orchestrators.wap.context import validate_asset_partition
        from phlo.orchestrators.wap.launch import verify_wap_execution

        try:
            binding = verify_wap_execution(
                context.run, capability_overrides=dict(spec.capability_overrides)
            )
            # The launch sealed which assets build its partition; an
            # unpartitioned asset in the run builds none.
            validate_asset_partition(
                binding, asset_key_from_string(spec.key).to_user_string(), runtime.partition_key
            )
        except (ValueError, PhloConfigError) as refused:
            # A run that is not what its launch sealed (selection, partition,
            # location, configuration), or that no launch prepared, stays
            # refused however often it retries.
            raise dg.Failure(
                description=str(refused),
                metadata={"error_type": type(refused).__name__, "retryable": False},
                allow_retries=False,
            ) from refused
    elif not isolated:
        refuse_unapproved_publish(spec)
    return runtime


def _run_without_futile_retries(
    spec: AssetSpec, runtime: DagsterRuntime, collected: list[Any]
) -> Any:
    """Run the asset; an error a retry cannot fix fails it without its retries."""
    assert spec.run is not None
    try:
        return run_asset_function(spec, runtime, passthrough=(dg.Failure,), collected=collected)
    except NonRetryableRunError as refused:
        logger.warning(
            "dagster_adapter_asset_error_not_retried",
            asset_key=spec.key,
            error_type=type(refused.cause).__name__,
            run_id=runtime.run_id,
        )
        raise dg.Failure(
            description=str(refused),
            metadata={"error_type": type(refused.cause).__name__, "retryable": False},
            allow_retries=False,
        ) from refused.__cause__


def _execute_asset(
    context: dg.AssetExecutionContext,
    spec: AssetSpec,
    *,
    runtime: DagsterRuntime | None = None,
    run_results: Iterable[Any] | None = None,
) -> Iterable[Any]:
    """Collect scoped results, then yield checks before propagating a deferred failure."""
    runtime = runtime or _asset_runtime(context, spec)
    results: list[Any] = []
    collected: list[Any] = []
    deferred_failure: Exception | None = None
    # Bind the physical Dagster run id so nested emissions (ingestion,
    # quality, catalog writes) join this attempt's observer run.
    # Retried attempts get fresh run ids, so each attempt keeps its own
    # run row and a failed attempt must not pin a retried run to "failed".
    # Collect results inside the scope so the generator never suspends
    # with ambient correlation bound on the worker thread.
    # A WAP run keeps its logical attempt across step retries, so a retry's
    # evidence is told apart by its try instead (phlo.hooks.step_try).
    with (
        phlo_observe.dagster_run_scope(context, asset_key=spec.key),
        step_try_scope(runtime._step_retry_number()),
    ):
        try:
            with phlo_observe.dagster_step(context) as step_event:
                # The project's own log lines and prints join the step, and a
                # failure records where in the project's code it was raised.
                with capture_user_output():
                    try:
                        # None means nothing to report, not a failed step on list(None).
                        raw_results = (
                            run_results
                            if run_results is not None
                            else _run_without_futile_retries(spec, runtime, collected)
                            if spec.run
                            else None
                        )
                        results = list(raw_results) if raw_results is not None else []
                    except Exception as exc:
                        # Annotating the step must never replace the error itself.
                        with suppress(Exception):
                            step_event.set(**describe_error(exc))
                        # A contract that failed is still a result Dagster must record.
                        # Dagster refuses one the asset does not declare, which would hide this error.
                        declared = {check.name for check in spec.checks}
                        results = [
                            item
                            for item in collected
                            if isinstance(item, CheckResult) and item.check_name in declared
                        ]
                        _report_checks(context, results)
                        raise
                if run_results is not None:
                    # A grouped build already did the work; this step only reports it.
                    step_event.set(**measured_work(results))
                # Materializations are reported after the step ends, so it says itself what it wrote.
                written = [
                    rows
                    for item in results
                    if isinstance(item, MaterializeResult)
                    and (rows := phlo_observe.rows_written(item.metadata)) is not None
                ]
                if written:
                    step_event.set(rows=sum(written))
                _report_asset_results(context, spec, runtime, results)
        except Exception as exc:
            if not results:
                raise
            deferred_failure = exc
    materialized = False
    for result in results:
        if isinstance(result, MaterializeResult):
            if deferred_failure is not None:
                continue
            metadata = _convert_metadata(result.metadata)
            if result.status:
                metadata.setdefault("status", dg.MetadataValue.text(result.status))
            rows = phlo_observe.rows_written(result.metadata)
            # Several partitions at once say nothing about the size of one.
            if not getattr(context, "has_partition_key_range", False):
                note_load(runtime, spec.key, rows)
            # Close the materialization scope before yielding so no ambient
            # context survives suspension on the executor thread.
            with phlo_observe.emit_materialization(context, asset_key=spec.key, rows=rows):
                pass
            materialized = True
            yield dg.MaterializeResult(asset_key=asset_key_from_string(spec.key), metadata=metadata)
        elif isinstance(result, CheckResult):
            severity = _severity_from_string(result.severity) or dg.AssetCheckSeverity.ERROR
            asset_check_key = asset_key_from_string(result.asset_key)
            metadata = _convert_metadata(result.metadata)
            yield dg.AssetCheckResult(
                passed=result.passed,
                check_name=result.check_name,
                asset_key=asset_check_key,
                metadata=metadata,
                severity=severity,
            )
    if deferred_failure is not None:
        raise deferred_failure
    if not materialized:
        # Dagster requires an output even when the run reported nothing.
        with phlo_observe.emit_materialization(context, asset_key=spec.key):
            pass
        yield dg.MaterializeResult(asset_key=asset_key_from_string(spec.key))


def _report_asset_results(
    context: dg.AssetExecutionContext, spec: AssetSpec, runtime: DagsterRuntime, results: list[Any]
) -> None:
    """Emit all in-band checks before raising the first failed materialization."""
    _report_checks(context, results)
    # Raise inside the step scope so it records failure, but defer propagation
    # until Dagster has consumed the check results outside the scope.
    for result in results:
        if not isinstance(result, MaterializeResult):
            continue
        status = str(result.status or "").lower()
        if status not in {"failure", "failed", "error"}:
            continue
        metadata = _convert_metadata(result.metadata)
        if result.status:
            metadata.setdefault("status", dg.MetadataValue.text(result.status))
        logger.warning(
            "dagster_adapter_asset_materialization_failed_status",
            asset_key=spec.key,
            status=result.status,
            run_id=runtime.run_id,
            partition_key=runtime.partition_key,
        )
        raise dg.Failure(
            description=failure_detail(result.metadata)
            or f"Asset run reported status '{result.status}'",
            metadata=metadata,
        )


def _report_checks(context: dg.AssetExecutionContext, results: Iterable[Any]) -> None:
    for result in results:
        if isinstance(result, CheckResult):
            # A passed check is informational unless it carries its own severity.
            result_severity = _severity_from_string(result.severity)
            phlo_observe.emit_asset_check(
                context,
                check_name=result.check_name,
                passed=result.passed,
                severity=(
                    result_severity.name.lower()
                    if result_severity is not None
                    else ("info" if result.passed else "error")
                ),
                asset_key=result.asset_key,
            )
