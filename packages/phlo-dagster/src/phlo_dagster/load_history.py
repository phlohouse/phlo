"""Dagster's loaded partitions, handed over and accepted (``phlo migrate history``).

Reads the newest materialization of every asset and partition from the Dagster
instance, and records another orchestrator's as runless materializations:
events without a run, which Dagster offers for work done elsewhere. They keep
the time of the original write, so a freshness policy does not take old data
for new, and name the original run in their metadata.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import dagster as dg
from dagster import DagsterEventType, DagsterInstance
from dagster._core.events import DagsterEvent, StepMaterializationData
from dagster._core.instance.utils import RUNLESS_JOB_NAME, RUNLESS_RUN_ID
from phlo.capabilities.load_history import AssetLoad, NoLoadHistory
from phlo.capabilities.runtime import runtime_ref_from_tags
from phlo.config.env import resolve_project_root
from phlo.wap_evidence import WapEvidence

from phlo_dagster.cli_dev import dev_dagster_home

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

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
            raise NoLoadHistory(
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


def _unpublished(instance: DagsterInstance, records: Sequence[Any]) -> set[str]:
    """Runs of these materializations whose staged batch was never published."""
    evidence = WapEvidence(resolve_project_root())
    run_ids = sorted({record.run_id for record in records} - {RUNLESS_RUN_ID})
    runs = instance.get_runs(filters=dg.RunsFilter(run_ids=run_ids)) if run_ids else []
    return {run.run_id for run in runs if evidence.is_unpublished(runtime_ref_from_tags(run.tags))}


def _earlier(
    instance: DagsterInstance, key: dg.AssetKey, partition: str | None, before: int
) -> Any | None:
    """The newest write older than storage id ``before`` that readers can see."""
    while True:
        records = instance.fetch_materializations(
            dg.AssetRecordsFilter(
                asset_key=key,
                asset_partitions=[partition] if partition is not None else None,
                before_storage_id=before,
            ),
            limit=_BATCH,
        ).records
        if not records:
            return None
        hidden = _unpublished(instance, records)
        for record in records:
            if record.run_id not in hidden:
                return record
        before = records[-1].storage_id


def newest_visible_writes(
    instance: DagsterInstance, keys: Sequence[dg.AssetKey]
) -> dict[dg.AssetKey, datetime]:
    """When each asset last wrote data its readers can see; one never written is absent.

    A run that stages its data counts only once it is published.
    """
    newest = {
        record.asset_entry.asset_key: record.asset_entry.last_materialization_record
        for record in (instance.get_asset_records(list(keys)) if keys else ())
        if record.asset_entry.last_materialization_record is not None
    }
    hidden = _unpublished(instance, list(newest.values()))
    found: dict[dg.AssetKey, datetime] = {}
    for key, record in newest.items():
        if record.run_id in hidden:
            record = _earlier(instance, key, None, record.storage_id)
        if record is not None:
            found[key] = datetime.fromtimestamp(record.timestamp, tz=UTC)
    return found


def _newest_loads(instance: DagsterInstance, key: dg.AssetKey) -> dict[str | None, AssetLoad]:
    """The newest published write of every partition (None: unpartitioned)."""
    by_id = {storage: partition for partition, storage in _newest_ids(instance, key).items()}
    ids = sorted(by_id)
    found: dict[str | None, AssetLoad] = {}
    for start in range(0, len(ids), _BATCH):
        batch = ids[start : start + _BATCH]
        records = instance.fetch_materializations(
            dg.AssetRecordsFilter(asset_key=key, storage_ids=batch), limit=len(batch)
        ).records
        hidden = _unpublished(instance, records)
        for newest in records:
            partition = by_id[newest.storage_id]
            record = (
                _earlier(instance, key, partition, newest.storage_id)
                if newest.run_id in hidden
                else newest
            )
            if record is not None:
                found[partition] = _load(".".join(key.path), partition, record)
    return found


def loaded_partitions(instance: DagsterInstance, key: dg.AssetKey) -> set[str]:
    """The partitions of an asset that its readers can see."""
    return {partition for partition in _newest_loads(instance, key) if partition is not None}


def list_loads() -> list[AssetLoad]:
    """The newest published materialization of every asset and partition Dagster knows."""
    with _instance(create=False) as instance:
        loads = [
            load
            for key in instance.all_asset_keys()
            for load in _newest_loads(instance, key).values()
        ]
    return sorted(loads, key=lambda load: (load.asset, load.partition or ""))


def accept_loads(loads: Sequence[AssetLoad]) -> int:
    """Record loads as runless materializations; skips those Dagster has as new or newer."""
    by_asset: dict[str, list[AssetLoad]] = {}
    # Dagster takes the event stored last for an asset's newest.
    for load in sorted(loads, key=lambda item: item.loaded_at):
        by_asset.setdefault(load.asset, []).append(load)
    accepted = 0
    with _instance(create=True) as instance:
        for asset, asset_loads in by_asset.items():
            key = dg.AssetKey(asset.split("."))
            known = _newest_loads(instance, key)
            for load in asset_loads:
                mine = known.get(load.partition)
                if mine is not None and load.loaded_at <= mine.loaded_at:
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
