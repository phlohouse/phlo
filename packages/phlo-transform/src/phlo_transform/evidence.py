"""Run evidence and lineage events for Phlo Transform runs.

A transform run reports itself through the same provider-neutral hook events
as dbt: ``transform.start`` and ``transform.end`` around the engine invocation,
with the built relations, and ``lineage.edges`` from each model's upstream
assets. Each carries this package's evidence provider, and the engine's run
report is recorded as the transform stage's artifact. The run-evidence store,
catalogues and lineage sinks then see phlo-transform tables without knowing
which engine built them.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping
from typing import Any

from phlo.capabilities import EvidenceProfileContributionSpec
from phlo.capabilities.runtime import RuntimeContext, routing_from_context
from phlo.hooks import (
    HookCorrelation,
    LineageEventContext,
    LineageEventEmitter,
    TransformEventContext,
    TransformEventEmitter,
)
from phlo.run_evidence import emit_observation

from phlo_transform.workspace import TransformWorkspace, WorkspaceModel

TOOL = "phlo-transform"
PROVIDER = "transform"
CONTRIBUTION_ID = "phlo-transform.transform"
# How a model ends when its table is what its SQL says.
BUILT = frozenset({"passed", "skipped", "cached"})


def evidence_profile_contributions() -> list[EvidenceProfileContributionSpec]:
    """Declare the transform stage this provider fills in the WAP profile."""
    from phlo.run_evidence.profiles import EvidenceProfileContribution
    from phlo.run_evidence.reconciliation import RequiredEvidenceRecord, RequiredEvidenceStage

    contribution = EvidenceProfileContribution(
        contribution_id=CONTRIBUTION_ID,
        provider=PROVIDER,
        profile_id="wap",
        profile_version="1",
        stages=(RequiredEvidenceStage(stage_type="transform", provider=PROVIDER),),
        required_records=(RequiredEvidenceRecord(family="artifact", minimum=1),),
    )
    return [EvidenceProfileContributionSpec(name=CONTRIBUTION_ID, provider=contribution)]


class RunEvents:
    """Emit one engine invocation's lifecycle and lineage events."""

    def __init__(
        self,
        workspace: TransformWorkspace,
        models: Mapping[str, WorkspaceModel],
        runtime: RuntimeContext | None,
        keys: Mapping[str, str],
    ) -> None:
        self._workspace = workspace
        self._models = dict(models)
        self._keys = dict(keys)
        routing = routing_from_context(runtime) if runtime is not None else None
        run_id = routing.run_id if routing is not None else None
        partition_key = routing.partition_key if routing is not None else None
        # The run-evidence store only keeps events correlated to a project, so
        # the project and attempt come from the same routing as ingestion.
        project_id = None if routing is None or routing.project_error else routing.project_id
        attempt = routing.attempt if routing is not None and routing.attempt else 1
        asset_key = next(iter(self._models)) if len(self._models) == 1 else None
        correlation = HookCorrelation(
            run_id=run_id,
            project_id=project_id,
            attempt=attempt,
            asset_key=asset_key,
            partition_key=partition_key,
            job_name=getattr(runtime, "job_name", None),
        )
        self._project_id = project_id
        self._run_id = run_id
        self._attempt = attempt
        self._asset_key = asset_key
        self._began = time.monotonic()
        tags = {"tool": TOOL}
        self._transform = TransformEventEmitter(
            TransformEventContext(
                tool=TOOL,
                project_dir=str(workspace.root),
                partition_key=partition_key,
                asset_key=asset_key,
                project_id=project_id,
                run_id=run_id,
                model_names=sorted(model.name for model in self._models.values()),
                tags=tags,
                correlation=correlation,
                evidence_provider=PROVIDER,
            )
        )
        self._lineage = LineageEventEmitter(
            LineageEventContext(
                project_id=project_id,
                run_id=run_id,
                tags=tags,
                correlation=correlation,
                evidence_provider=PROVIDER,
            )
        )

    def relations(self, models: Mapping[str, WorkspaceModel]) -> dict[str, str]:
        """Map each asset key to the relation the engine writes."""
        return {key: model.target for key, model in models.items()}

    def relations_read(self, models: Mapping[str, WorkspaceModel]) -> dict[str, str]:
        """Map the asset key of each model that ``models`` read to its relation.

        A run of one model has the others only as names, and a reader of the lineage
        knows a table by its relation.
        """
        read = {dep for model in models.values() for dep in model.depends_on}
        return {
            self._keys[model.name]: model.target
            for model in self._workspace.models
            if model.name in read and model.name in self._keys
        }

    def tables_read(self, models: Mapping[str, WorkspaceModel]) -> dict[str, dict[str, list[str]]]:
        """Return which source tables each model reads from each asset that writes them."""
        readers: dict[str, dict[str, list[str]]] = {}
        for key, model in models.items():
            for source in model.sources:
                for asset in self._workspace.assets_behind(source):
                    readers.setdefault(key, {}).setdefault(asset, []).append(source)
        return readers

    def edges(self, models: Mapping[str, WorkspaceModel]) -> list[tuple[str, str]]:
        """Return upstream asset -> model asset edges for ``models``."""
        edges: list[tuple[str, str]] = []
        for key, model in models.items():
            upstream = [self._keys[dep] for dep in model.depends_on if dep in self._keys]
            for source in model.sources:
                upstream.extend(self._workspace.assets_behind(source))
            for source in dict.fromkeys(upstream):
                edges.append((source, key))
        return edges

    def start(self) -> None:
        """Report that the engine invocation started."""
        self._began = time.monotonic()
        self._transform.emit_start()

    def finish(
        self,
        *,
        error: str | None,
        payload: Mapping[str, Any] | None,
        checks: Mapping[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        """Report the invocation's outcome, then the lineage of the models it built.

        ``checks`` has the results of each model's tests by asset key.
        """
        report = payload or {}
        self._transform.emit_end(
            status="failure" if error else "success",
            error=error,
            metrics={
                "elapsed_seconds": time.monotonic() - self._began,
                "relations": self.relations(self._models),
                "transform_run_id": report.get("run_id"),
                "transform_plan_id": report.get("plan_id"),
                "transform_status": report.get("status"),
                "transform_counts": report.get("counts") or {},
                **({"quality_checks": dict(checks)} if checks else {}),
            },
        )
        if payload:
            self._record_run_report(payload, error=error)
        ended = {
            item.get("model"): item.get("status")
            for item in report.get("models") or ()
            if isinstance(item, Mapping)
        }
        # One model that fails says nothing about where the others come from.
        built = {
            key: model
            for key, model in self._models.items()
            if not error or ended.get(model.name) in BUILT
        }
        if edges := self.edges(built):
            self._lineage.emit_edges(
                edges=edges,
                asset_keys=list(built),
                metadata={
                    "source": TOOL,
                    "relations": {**self.relations_read(built), **self.relations(built)},
                    "tables_read": self.tables_read(built),
                },
                operation_id=f"transform:{report.get('run_id') or 'run'}",
            )

    def _record_run_report(self, report: Mapping[str, Any], *, error: str | None) -> None:
        """Record the engine's run report as the transform stage's artifact."""
        if not self._project_id or not self._run_id:
            return
        content = json.dumps(report, sort_keys=True, default=str).encode("utf-8")
        checksum = hashlib.sha256(content).hexdigest()
        engine_run = str(report.get("run_id") or checksum[:16])
        key = self._asset_key or "run"
        emit_observation(
            project_id=self._project_id,
            run_id=self._run_id,
            attempt=self._attempt,
            observation_type="transform",
            status="failed" if error else "success",
            producer=TOOL,
            evidence_provider=PROVIDER,
            # The artifact belongs to the transform stage the engine's own
            # events opened, so it names the same tool.
            tool=TOOL,
            asset_key=self._asset_key,
            artifacts=[
                {
                    "artifact_id": f"{self._attempt}:{TOOL}:{key}:{engine_run}",
                    "artifact_kind": "transform_run_report",
                    "content_type": "application/json",
                    "checksum": checksum,
                    "resource_identity": {
                        "resource_type": "transform_run_report",
                        "resource_id": f"{key}:{engine_run}",
                        "tenant": self._project_id,
                        "attributes": {},
                    },
                }
            ],
            resources=_built_relations(report, self._project_id),
            identity_parts=("run_report", key, checksum),
        )


def _built_relations(report: Mapping[str, Any], project_id: str) -> list[dict[str, Any]]:
    """The relations the engine wrote, as output resources of the run.

    A run that only built transform models wrote tables all the same; without
    these it would have no resource evidence. A relation is named without its
    catalog, so its identity is the same on a run's branch and on the target.
    """
    resources = []
    for model in report.get("models") or ():
        if not isinstance(model, Mapping) or model.get("status") != "passed":
            continue
        target = model.get("target")
        if not isinstance(target, str) or not target:
            continue
        parts = [part.strip('"') for part in target.split(".")]
        name = ".".join(parts[-2:])
        resources.append(
            {
                "resource_kind": "transform_relation",
                "role": "output",
                "table_name": name,
                "catalog": parts[0] if len(parts) == 3 else None,
                "resource_identity": {
                    "resource_type": "table",
                    "resource_id": name,
                    "tenant": project_id,
                    "attributes": {"model": str(model.get("model") or name)},
                },
            }
        )
    return resources


__all__ = ["BUILT", "CONTRIBUTION_ID", "PROVIDER", "RunEvents", "evidence_profile_contributions"]
