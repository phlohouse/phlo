"""Names phlo gives its Airflow DAGs and assets.

One DAG runs one phlo asset (or one provider group of assets that a single
source lands together). The names are derived from asset keys so the CLI, the
Observatory launcher and the DAG file agree without a lookup table.
"""

from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING

from phlo.orchestrators.grouping import group_asset_specs

if TYPE_CHECKING:
    from collections.abc import Iterable

    from phlo.capabilities.specs import AssetSpec

DAG_PREFIX = "phlo_"
GROUP_DAG_PREFIX = "phlo_group_"
WATCH_DAG_PREFIX = "phlo_watch_"
CRON_DAG_PREFIX = "phlo_cron_"
WAP_CRON_DAG_PREFIX = "phlo_wap_cron_"
PLATFORM_DAG_PREFIX = "phlo_platform_"
ASSET_URI_SCHEME = "phlo"
TAG = "phlo"
# Marks the DAGs that run assets (not watch or platform DAGs), for readers.
ASSET_TAG = "phlo-asset"

# Between the DAG and the run in a phlo run ID.
RUN_ID_SEPARATOR = "~"

_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]")


def _safe(value: str) -> str:
    return _UNSAFE.sub("_", value)


def asset_dag_id(asset_key: str) -> str:
    """The DAG that materializes one asset."""
    return f"{DAG_PREFIX}{_safe(asset_key)}"


def group_dag_id(group_name: str, asset_keys: list[str]) -> str:
    """The DAG that runs a provider group; the member keys keep two groups apart."""
    digest = hashlib.sha256("\0".join(sorted(asset_keys)).encode()).hexdigest()[:8]
    return f"{GROUP_DAG_PREFIX}{_safe(group_name)}_{digest}"


def watch_dag_id(asset_key: str) -> str:
    """The DAG that polls a watched asset's source and starts its run on change."""
    return f"{WATCH_DAG_PREFIX}{_safe(asset_key)}"


def cron_dag_id(cron: str) -> str:
    """The DAG that starts one cron's assets in the order they depend on each other."""
    return f"{CRON_DAG_PREFIX}{hashlib.sha256(cron.encode()).hexdigest()[:10]}"


def wap_cron_dag_id(cron: str) -> str:
    """The DAG that launches one cron's assets as write-audit-publish batches."""
    return f"{WAP_CRON_DAG_PREFIX}{hashlib.sha256(cron.encode()).hexdigest()[:10]}"


# Under WAP, the DAG that starts launches asked for from the Observatory.
REQUESTS_DAG_ID = f"{DAG_PREFIX}wap_requests"
REQUEST_TRIGGER = "request"


def request_dag_run_id(logical_run_id: str) -> str:
    """The run of ``REQUESTS_DAG_ID`` that starts one requested launch."""
    return f"{REQUEST_TRIGGER}__{logical_run_id}"


def platform_dag_id(name: str) -> str:
    """A DAG for one of phlo's own jobs (retention, alerts)."""
    return f"{PLATFORM_DAG_PREFIX}{_safe(name)}"


def phlo_run_id(dag_id: str, dag_run_id: str) -> str:
    """The ID phlo gives a DAG run: two DAGs can have a run of the same name."""
    return f"{dag_id}{RUN_ID_SEPARATOR}{dag_run_id}"


def split_run_id(run_id: str) -> tuple[str, str]:
    """The DAG id and DAG run id of a phlo run id; ValueError when it is not one."""
    dag_id, separator, dag_run_id = run_id.partition(RUN_ID_SEPARATOR)
    if not separator or not dag_id or not dag_run_id:
        raise ValueError(f"{run_id!r} is not an Airflow run id")
    return dag_id, dag_run_id


def asset_uri(asset_key: str) -> str:
    """The Airflow asset URI for a phlo asset, so Airflow draws the lineage."""
    return f"{ASSET_URI_SCHEME}://asset/{asset_key}"


MATERIALIZE_TASK = "materialize"
# The note of a run that phlo cancelled, which Airflow itself knows only as failed.
CANCEL_NOTE_PREFIX = "Cancelled by phlo"
# The XCom of a materialize task that wrote its data and then failed on a check.
FAILED_WRITES_XCOM_KEY = "phlo_failed_writes"


def check_results_xcom_key(asset_key: str) -> str:
    """The XCom of the materialize task that holds one asset's in-band check results."""
    return f"phlo_checks__{_safe(asset_key)}"


def check_task_id(asset_key: str, check_name: str) -> str:
    """The task that runs one asset check; the assets of a group can share a check's name."""
    return f"check__{_safe(asset_key)}__{_safe(check_name)}"


def asset_dag_ids(assets: Iterable[AssetSpec]) -> dict[str, str]:
    """Which DAG runs each asset, as ``build_dags`` names them."""
    result: dict[str, str] = {}
    for members in group_asset_specs(list(assets)):
        run = members[0].run
        if len(members) > 1 and run is not None and run.group is not None:
            dag_id = group_dag_id(run.group.name, [spec.key for spec in members])
        else:
            dag_id = asset_dag_id(members[0].key)
        for spec in members:
            result[spec.key] = dag_id
    return result
