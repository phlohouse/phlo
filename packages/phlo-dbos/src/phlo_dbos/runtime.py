"""The phlo runtime context for code running in a DBOS step."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from phlo._correlation import resolve_project_identity
from phlo.capabilities.runtime import (
    DataInterval,
    RuntimeContext,
    RuntimeRouting,
    attempt_from_tags,
    capability_overrides_from_tags,
    configured_project_id,
    runtime_ref_from_tags,
)
from phlo.orchestrators.partition_windows import partition_interval

if TYPE_CHECKING:
    from phlo.capabilities.specs import PartitionSpec


@dataclass(frozen=True)
class DbosRuntime(RuntimeContext):
    """``RuntimeContext`` over one step of a phlo run."""

    run: str
    job_name: str
    asset_key: str | None
    partition: str | None
    launch_tags: dict[str, str]
    attempt: int = 1
    partitions: PartitionSpec | None = None
    asset_capability_overrides: dict[str, str] = field(default_factory=dict)
    runtime_resources: dict[str, Any] = field(default_factory=dict)
    group_execution: bool = False

    @property
    def run_id(self) -> str:
        return self.run

    @property
    def partition_key(self) -> str | None:
        return self.partition

    @property
    def data_interval(self) -> DataInterval | None:
        return partition_interval(self.partitions, self.partition_key)

    @property
    def tags(self) -> dict[str, str]:
        """The launch's tags, plus which orchestrator runs it."""
        return {"phlo/orchestrator": "dbos", **self.launch_tags}

    @property
    def logger(self) -> Any:
        return logging.getLogger(f"phlo.asset.{self.asset_key or self.job_name}")

    @property
    def resources(self) -> dict[str, Any]:
        return dict(self.runtime_resources)

    @property
    def routing(self) -> RuntimeRouting:
        tags = self.tags
        capability_overrides = capability_overrides_from_tags(tags)
        for capability_type, provider_name in self.asset_capability_overrides.items():
            capability_overrides.setdefault(capability_type, provider_name)
        attempt, attempt_error = attempt_from_tags(tags)
        if "phlo/attempt" not in tags:
            attempt = self.attempt
        project = resolve_project_identity(tags, configured_project_id())
        mode = tags.get("phlo/interval_mode", "scheduled")
        if mode not in ("scheduled", "replay"):
            raise ValueError("Interval mode must be 'scheduled' or 'replay'")
        return RuntimeRouting(
            environment=tags.get("environment") or tags.get("env"),
            ref=runtime_ref_from_tags(tags),
            partition_key=self.partition_key,
            run_id=tags.get("phlo/run_id") or self.run_id,
            project_id=project.project_id,
            project_error=project.error,
            attempt=attempt,
            attempt_error=attempt_error,
            resources=self.resources,
            feature_flags={
                key.removeprefix("feature/"): value
                for key, value in tags.items()
                if key.startswith("feature/")
            },
            capability_overrides=capability_overrides,
            data_interval=self.data_interval,
            interval_mode="replay" if mode == "replay" else "scheduled",
        )

    def get_resource(self, name: str) -> Any:
        return self.runtime_resources[name]
