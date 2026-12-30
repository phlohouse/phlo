"""Sling replication executor with hook event emission.

This module provides the execution engine for Sling-based data replication
within the phlo platform. It wraps the Sling library with phlo's hook system
to enable event emission, telemetry collection, and standardized result
handling.

Classes:
    SlingIngester: Implements the BaseIngester interface for Sling replication.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from phlo.exceptions import PhloConfigError
from phlo.hooks import (
    HookCorrelation,
    IngestionEventContext,
    IngestionEventEmitter,
    TelemetryEventContext,
    TelemetryEventEmitter,
)
from phlo.logging import log_event
from phlo.operations.ingestion import BaseIngester, IngestionResult

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from phlo_sling.registry import ReplicationConfig


class SlingIngester(BaseIngester):
    """Sling-specific implementation of the ingestion engine.

    Mirrors DltIngester: wraps Sling execution with hook event emission, timing,
    and standardized IngestionResult output. ``context`` carries the orchestrator
    runtime, ``replication_config`` the replication-level configuration,
    ``source_func`` the decorated user function, and ``overrides`` its optional
    runtime overrides.

    Example:
        Execute a Sling replication::

            ingester = SlingIngester(
                context=runtime_context,
                logger=logger,
                replication_config=config,
                source_func=user_func,
                overrides={"where": "updated_at > '2024-01-01'"},
            )
            result = ingester.run_ingestion(partition_key="2024-01-15")
    """

    def __init__(
        self,
        context: Any,
        logger: Any,
        replication_config: ReplicationConfig,
        source_func: Callable[..., Any],
        overrides: dict[str, Any] | None = None,
    ):
        """Initialize the Sling ingester from runtime context and configuration."""
        super().__init__(context, logger)
        self.replication_config = replication_config
        self.source_func = source_func
        self.overrides = overrides or {}

    def run_ingestion(
        self, partition_key: str | None, parameters: dict[str, Any]
    ) -> IngestionResult:
        """Run the configured Sling replication flow.

        Emits hook events for start, completion, and failure, then returns an
        IngestionResult with status, row counts, and metadata. Re-raises any Sling
        execution exception after emitting failure events.
        """
        parameters = parameters or {}
        run_id = parameters.get("run_id", "unknown")
        config = self.replication_config

        emitter = IngestionEventEmitter(
            IngestionEventContext(
                producer="phlo-sling",
                asset_key=config.asset_key,
                table_name=config.full_table_name,
                group_name=config.group_name,
                partition_key=partition_key,
                run_id=run_id,
                tags={"group": config.group_name, "source": "sling", "mode": config.mode},
                correlation=HookCorrelation(
                    run_id=run_id,
                    asset_key=config.asset_key,
                    partition_key=partition_key,
                    job_name=getattr(self.context, "job_name", None),
                ),
            )
        )
        telemetry = TelemetryEventEmitter(
            TelemetryEventContext(
                tags={
                    "asset": config.asset_key,
                    "group": config.group_name,
                    "source": "sling",
                    "mode": config.mode,
                },
                correlation=HookCorrelation(
                    run_id=run_id,
                    asset_key=config.asset_key,
                    partition_key=partition_key,
                    job_name=getattr(self.context, "job_name", None),
                ),
            )
        )

        log_event(self.logger, "info", "starting_sling_replication", partition_key=partition_key)
        start_time = time.time()
        emitter.emit_start()

        try:
            from phlo_sling.connections import apply_sling_connection_env
            from phlo_sling.runtime import run_sling, sling_module

            Sling = sling_module().Sling

            # Connections must be in the environment before Sling resolves
            # src_conn/tgt_conn names; auto-discovered values never overwrite
            # variables that are already set, phlo.yaml connections do.
            apply_sling_connection_env(names=self._connection_names())
            if config.staged or not self._has_destination():
                return self._run_staged(partition_key, emitter, start_time)
            sling_kwargs = self._build_sling_kwargs(partition_key)
            sling_config = Sling(**sling_kwargs)

            log_event(
                self.logger,
                "debug",
                "sling_execution_started",
                stream_name=config.stream_name,
                mode=config.mode,
            )

            sling_start = time.time()
            rows_inserted = run_sling(sling_config) or 0
            sling_elapsed = time.time() - sling_start

            total_elapsed = time.time() - start_time
            log_event(
                self.logger,
                "info",
                "sling_replication_completed",
                partition_key=partition_key,
                rows_inserted=rows_inserted,
                sling_elapsed_seconds=sling_elapsed,
                total_elapsed_seconds=total_elapsed,
            )

            emitter.emit_end(
                status="success",
                metrics={
                    "rows_inserted": rows_inserted,
                    "sling_elapsed_seconds": sling_elapsed,
                    "total_elapsed_seconds": total_elapsed,
                },
            )

            return IngestionResult(
                status="success",
                rows_inserted=rows_inserted,
                rows_deleted=0,
                metadata={
                    "sling_elapsed_seconds": sling_elapsed,
                    "total_elapsed_seconds": total_elapsed,
                    "stream_name": config.stream_name,
                    "mode": config.mode,
                },
            )

        except Exception as exc:
            total_elapsed = time.time() - start_time
            emitter.emit_end(
                status="failure",
                metrics={"total_elapsed_seconds": total_elapsed},
                error=str(exc),
            )
            telemetry.emit_log(
                name="sling.replication.failure",
                level="error",
                payload={"error": str(exc), "elapsed_seconds": total_elapsed},
            )
            raise

    def _connection_names(self) -> list[str | None]:
        """The source and target connection names, after the function's overrides."""
        config = self.replication_config
        return [
            self.overrides.get("src_conn") or config.source_conn,
            self.overrides.get("tgt_conn") or config.target_conn,
        ]

    def _has_destination(self) -> bool:
        """Whether the config or the function's overrides name a Sling destination.

        Without one, Sling stages the rows and phlo commits them to the
        project's table store, whichever engine provides it.
        """
        config = self.replication_config
        return bool(
            config.target_conn
            or config.object
            or self.overrides.get("tgt_conn")
            or self.overrides.get("tgt_object")
        )

    def _run_staged(
        self, partition_key: str | None, emitter: Any, start_time: float
    ) -> IngestionResult:
        """Stage Sling's output privately, apply the shared policies, then commit."""
        from phlo.capabilities.change_merge import require_change_merge_support
        from phlo.ingest_policies import IngestPolicies

        from phlo_sling.runtime import run_sling, sling_module
        from phlo_sling.staged import (
            commit_staged,
            incremental_filter,
            private_staging_dir,
            refuse_composite_key,
            refuse_narrowed_soft_delete,
            resolve_key_if_needed,
            resolve_table_store,
        )

        Sling = sling_module().Sling

        config = self.replication_config
        policies = IngestPolicies(
            pii=config.pii,
            on_schema_change=config.on_schema_change,
            schema_policy=config.schema_policy,
            change_tracking=config.change_tracking,
        )
        refuse_composite_key(config)
        key = resolve_key_if_needed(policies)  # fail closed before the source is read
        table_store = resolve_table_store(self.context)
        if config.change_tracking is not None:
            # Refuse a store that cannot track changes before Sling reads the source.
            require_change_merge_support(table_store, config.change_tracking)
        branch = (getattr(self.context, "tags", None) or {}).get("phlo/ref", "main")

        with private_staging_dir() as staging:

            def log(event: str, **fields: Any) -> None:
                log_event(self.logger, "info", event, **fields)

            bookmark = incremental_filter(
                config=config, policies=policies, table_store=table_store, branch=branch, log=log
            )
            sling_kwargs = self._build_sling_kwargs(
                partition_key, staging=staging, extra_where=bookmark
            )
            # Config and run overrides are both in by now, before Sling reads anything.
            refuse_narrowed_soft_delete(config, sling_kwargs.get("where"))
            sling_start = time.time()
            run_sling(Sling(**sling_kwargs))
            sling_elapsed = time.time() - sling_start
            metrics = commit_staged(
                staging=staging,
                config=config,
                policies=policies,
                table_store=table_store,
                branch=branch,
                key=key,
                log=log,
            )

        total_elapsed = time.time() - start_time
        emitter.emit_end(
            status="success",
            metrics={
                "rows_inserted": metrics["rows_inserted"],
                "sling_elapsed_seconds": sling_elapsed,
                "total_elapsed_seconds": total_elapsed,
            },
        )
        return IngestionResult(
            status="success",
            rows_inserted=metrics["rows_inserted"],
            rows_deleted=metrics["rows_deleted"],
            metadata={
                "sling_elapsed_seconds": sling_elapsed,
                "total_elapsed_seconds": total_elapsed,
                "stream_name": config.stream_name,
                "mode": config.mode,
                "staged": True,
                **{
                    name: metrics[name]
                    for name in ("rows_updated", "rows_unchanged")
                    if name in metrics
                },
            },
        )

    def _build_sling_kwargs(
        self,
        partition_key: str | None,
        staging: Path | None = None,
        extra_where: str | None = None,
    ) -> dict[str, Any]:
        """Build keyword arguments for the Sling constructor.

        Merges static ReplicationConfig values with runtime overrides and injects a
        dynamic WHERE clause from ``partition_key``. Raise PhloConfigError when no
        target object can be determined.
        """
        config = self.replication_config

        kwargs: dict[str, Any] = {
            "src_conn": config.source_conn,
            "src_stream": config.stream_name,
            "mode": config.mode,
        }

        if config.target_conn:
            kwargs["tgt_conn"] = config.target_conn
        if config.object:
            kwargs["tgt_object"] = config.object
        if config.primary_key:
            kwargs["primary_key"] = config.primary_key
        if config.update_key:
            kwargs["update_key"] = config.update_key
        if config.select:
            kwargs["select"] = config.select
        if config.where:
            kwargs["where"] = config.where
        if config.source_options:
            kwargs["src_options"] = config.source_options
        if config.target_options:
            kwargs["tgt_options"] = config.target_options

        kwargs.update(self.overrides)
        _apply_target_bulk_setting(kwargs)
        if extra_where:
            existing = kwargs.get("where")
            kwargs["where"] = f"({existing}) AND {extra_where}" if existing else extra_where
        if staging is not None:
            from phlo_sling.staged import staging_overrides

            # Sling writes only to the private staging directory, never to a
            # queryable target, whatever target the config or overrides name.
            for target_key in ("tgt_conn", "tgt_object", "tgt_options"):
                kwargs.pop(target_key, None)
            kwargs.update(staging_overrides(staging))

        target_object = kwargs.get("tgt_object")
        if not target_object and kwargs.get("tgt_conn"):
            kwargs["tgt_object"] = config.full_table_name
        elif not target_object:
            raise PhloConfigError(
                message="Sling replication requires a destination object",
                suggestions=[
                    f"Set target_conn to a Sling connection so phlo can target {config.full_table_name}",
                    "Or return a tgt_object/tgt_conn override from the decorated function",
                    "Or set object=... for file-based targets",
                ],
            )

        return kwargs


def _apply_target_bulk_setting(kwargs: dict[str, Any]) -> None:
    """Merge the target connection's bulk setting under any explicit target options."""
    from phlo_sling.connections import target_bulk_options

    defaults = target_bulk_options(kwargs.get("tgt_conn"))
    if defaults:
        kwargs["tgt_options"] = {**defaults, **(kwargs.get("tgt_options") or {})}
