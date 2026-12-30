"""Airflow's loaded partitions, handed over and accepted (``phlo migrate history``).

Runs where Airflow's database can be reached (the scheduler's container). Reads
the newest asset event of every asset and partition, and records another
orchestrator's loads as asset events at the time of the original write. Events
stored this way queue no DAG run; the API's would, and would carry today's time.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from phlo.capabilities.load_history import AssetLoad, NoLoadHistory
from phlo.config.env import resolve_project_root
from phlo.wap_evidence import WapEvidence

from phlo_airflow import alerting, descriptor, naming

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from datetime import datetime

_BATCH = 500
# A batch that waits to be published can have written an asset many times.
_RECENT = 200


def list_loads() -> list[AssetLoad]:
    """The newest write of every asset and partition Airflow knows."""
    if not os.environ.keys() & {"AIRFLOW_HOME", "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"}:
        # Importing Airflow without its settings would create an empty database.
        raise NoLoadHistory(
            message="Airflow is not set up on this machine",
            suggestions=["Leave out --local to read it from the project's stack"],
        )
    from airflow.utils.session import create_session

    with create_session() as session:
        newest = _newest(session)
    return sorted(newest.values(), key=lambda load: (load.asset, load.partition or ""))


def newest_loads(assets: Collection[str]) -> dict[str, datetime]:
    """When each asset last wrote what readers can see, asked for inside a task.

    Airflow keeps its database from tasks, and answers them about one asset at a time.
    """
    from airflow.sdk.execution_time.context import InletEventsAccessor

    evidence = WapEvidence(resolve_project_root())
    newest: dict[str, datetime] = {}
    for asset in assets:
        events = InletEventsAccessor(asset_name=asset, asset_uri=naming.asset_uri(asset))
        times = [alerting.last_failed_write(asset)]
        for event in events.ascending(False).limit(_RECENT):
            written = descriptor.written(event.extra)
            by_phlo = event.source_dag_id and event.source_run_id
            if descriptor.accepted_run_id(written) is None and not by_phlo:
                continue  # Someone reported this event by hand; phlo wrote no data for it.
            if not evidence.is_unpublished(written.get("ref")):
                times.append(event.timestamp)
                break
        if found := [moment for moment in times if moment is not None]:
            newest[asset] = max(found)
    return newest


def accept_loads(loads: Sequence[AssetLoad]) -> int:
    """Record loads as asset events; skips those Airflow has as new or newer."""
    from airflow.models.asset import AssetEvent
    from airflow.utils.session import create_session

    with create_session() as session:
        known = _newest(session)
        new = [
            load
            for load in loads
            if (mine := known.get((load.asset, load.partition))) is None
            or load.loaded_at > mine.loaded_at
        ]
        asset_ids = _asset_ids(session, {load.asset for load in new})
        for load in new:
            session.add(
                AssetEvent(
                    asset_id=asset_ids[load.asset],
                    timestamp=load.loaded_at,
                    extra=descriptor.accepted_extra(partition=load.partition, run_id=load.run_id),
                )
            )
        # The freshness check reads the newest write of the asset from here.
        newest: dict[str, datetime] = {}
        for load in [*known.values(), *new]:
            newest[load.asset] = max(newest.get(load.asset, load.loaded_at), load.loaded_at)
        for asset in {load.asset for load in new}:
            alerting.store_materialized(session, asset, newest[asset])
    return len(new)


def _newest(session: Any) -> dict[tuple[str, str | None], AssetLoad]:
    found: dict[tuple[str, str | None], AssetLoad] = {}
    for load in [*_event_loads(session), *_failed_check_loads(session)]:
        key = (load.asset, load.partition)
        if key not in found or load.loaded_at > found[key].loaded_at:
            found[key] = load
    return found


def _event_loads(session: Any) -> list[AssetLoad]:
    from airflow.models.asset import AssetEvent, AssetModel
    from sqlalchemy import select

    evidence = WapEvidence(resolve_project_root())
    rows = session.execute(
        select(
            AssetModel.name,
            AssetEvent.timestamp,
            AssetEvent.extra,
            AssetEvent.source_dag_id,
            AssetEvent.source_run_id,
            AssetEvent.partition_key,
        )
        .join(AssetEvent, AssetEvent.asset_id == AssetModel.id)
        .where(AssetModel.uri.startswith(f"{naming.ASSET_URI_SCHEME}://"))
        .execution_options(yield_per=_BATCH)
    )
    loads = []
    for name, timestamp, extra, dag_id, dag_run_id, partition_key in rows:
        written = descriptor.written(extra)
        accepted = descriptor.accepted_run_id(written)
        if accepted is None and not (dag_id and dag_run_id):
            continue  # Someone reported this event by hand; phlo wrote no data for it.
        if evidence.is_unpublished(written.get("ref")):
            continue
        loads.append(
            AssetLoad(
                asset=name,
                partition=written.get("partition") or partition_key,
                loaded_at=timestamp,
                run_id=(accepted or None)
                if accepted is not None
                else naming.phlo_run_id(dag_id, dag_run_id),
            )
        )
    return loads


def _failed_check_loads(session: Any) -> list[AssetLoad]:
    """Writes whose own checks then failed the task, for which Airflow keeps no event."""
    from airflow.models.xcom import XComModel
    from sqlalchemy import select

    rows = session.execute(
        select(XComModel.dag_id, XComModel.run_id, XComModel.timestamp, XComModel.value).where(
            XComModel.key == naming.FAILED_WRITES_XCOM_KEY
        )
    )
    return [
        AssetLoad(
            asset=write["asset"],
            partition=write["partition"],
            loaded_at=timestamp,
            run_id=naming.phlo_run_id(dag_id, run_id),
        )
        for dag_id, run_id, timestamp, value in rows
        for write in descriptor.stored_json(value) or []
    ]


def _asset_ids(session: Any, assets: set[str]) -> dict[str, int]:
    """Each asset's row in Airflow, which parsing the project's DAGs completes later."""
    from airflow.models.asset import AssetModel
    from sqlalchemy import select

    if not assets:
        return {}
    by_name = {
        model.name: model
        for model in session.scalars(
            select(AssetModel).where(AssetModel.uri.in_([naming.asset_uri(key) for key in assets]))
        )
    }
    for key in assets - by_name.keys():
        by_name[key] = AssetModel(name=key, uri=naming.asset_uri(key), group="phlo", extra={})
        session.add(by_name[key])
    session.flush()
    return {key: by_name[key].id for key in assets}
