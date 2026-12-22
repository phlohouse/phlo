"""Dagster's loaded partitions, handed over and accepted (``phlo migrate history``).

Reads the newest materialization of every asset and partition from the Dagster
instance, and records another orchestrator's as runless materializations:
events without a run, which Dagster offers for work done elsewhere. They keep
the time of the original write, so a freshness policy does not take old data
for new, and name the original run in their metadata.
"""

from __future__ import annotations

import os
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import dagster as dg
from dagster import DagsterEventType, DagsterInstance
from dagster._core.events import DagsterEvent, StepMaterializationData
from dagster._core.instance.utils import RUNLESS_JOB_NAME, RUNLESS_RUN_ID
from phlo.capabilities.load_history import AssetLoad
from phlo.config.env import resolve_project_root

from phlo_dagster.cli_dev import dev_dagster_home

RUN_ID_METADATA = "phlo/loaded_by_run"
_BATCH = 500


@contextmanager
def _instance(*, create: bool) -> Generator[DagsterInstance]:
    """The instance of this process: ``DAGSTER_HOME``, else the one of ``phlo dev``."""
    if os.environ.get("DAGSTER_HOME"):
        with DagsterInstance.get() as instance:
            yield instance
        return
    home = dev_dagster_home(resolve_project_root())
    if not home.is_dir():
        if not create:
            from phlo.exceptions import PhloConfigError

            raise PhloConfigError(
                message=f"Dagster has no history on this machine: {home} does not exist",
                suggestions=[
                    "Set DAGSTER_HOME to the folder Dagster ran with",
                    "Leave out --local when Dagster runs in the project's stack",
                ],
            )
        home.mkdir(parents=True)
    with DagsterInstance.from_config(str(home)) as instance:
        yield instance


def _newest_ids(instance: DagsterInstance, key: dg.AssetKey) -> dict[str | None, int]:
    """The storage id of the newest materialization per partition (None: unpartitioned)."""
    found: dict[str | None, int] = dict(
        instance.event_log_storage.get_latest_storage_id_by_partition(
            key, DagsterEventType.ASSET_MATERIALIZATION
        )
    )
    if not found:
        newest = instance.fetch_materializations(key, limit=1).records
        if newest:
            found[None] = newest[0].storage_id
    return found


def _load(asset: str, partition: str | None, record: Any) -> AssetLoad:
    imported = record.asset_materialization.metadata.get(RUN_ID_METADATA)
    run_id = record.run_id if record.run_id != RUNLESS_RUN_ID else None
    return AssetLoad(
        asset=asset,
        partition=partition,
        loaded_at=datetime.fromtimestamp(record.timestamp, tz=UTC),
        run_id=str(imported.value) if imported is not None else run_id,
    )


def list_loads() -> list[AssetLoad]:
    """The newest materialization of every asset and partition Dagster knows."""
    loads: list[AssetLoad] = []
    with _instance(create=False) as instance:
        for key in instance.all_asset_keys():
            newest = _newest_ids(instance, key)
            by_id = {storage_id: partition for partition, storage_id in newest.items()}
            ids = sorted(by_id)
            for start in range(0, len(ids), _BATCH):
                batch = ids[start : start + _BATCH]
                result = instance.fetch_materializations(
                    dg.AssetRecordsFilter(asset_key=key, storage_ids=batch), limit=len(batch)
                )
                loads.extend(
                    _load(".".join(key.path), by_id[record.storage_id], record)
                    for record in result.records
                )
    return sorted(loads, key=lambda load: (load.asset, load.partition or ""))


def accept_loads(loads: Sequence[AssetLoad]) -> int:
    """Record loads as runless materializations; skips what Dagster already has."""
    by_asset: dict[str, list[AssetLoad]] = {}
    # Dagster takes the event stored last for an asset's newest.
    for load in sorted(loads, key=lambda item: item.loaded_at):
        by_asset.setdefault(load.asset, []).append(load)
    accepted = 0
    with _instance(create=True) as instance:
        for asset, asset_loads in by_asset.items():
            key = dg.AssetKey(asset.split("."))
            known = _newest_ids(instance, key)
            for load in asset_loads:
                if load.partition in known:
                    continue
                _record(instance, key, load)
                accepted += 1
    return accepted


def _record(instance: DagsterInstance, key: dg.AssetKey, load: AssetLoad) -> None:
    metadata = {RUN_ID_METADATA: load.run_id} if load.run_id else {}
    materialization = dg.AssetMaterialization(
        asset_key=key,
        partition=load.partition,
        description="Loaded before this project moved to this stack",
        metadata=metadata,
    )
    # report_runless_asset_event would stamp the event with the current time.
    instance.report_dagster_event(
        DagsterEvent(
            event_type_value=DagsterEventType.ASSET_MATERIALIZATION.value,
            job_name=RUNLESS_JOB_NAME,
            event_specific_data=StepMaterializationData(materialization),
        ),
        run_id=RUNLESS_RUN_ID,
        timestamp=load.loaded_at.timestamp(),
    )
