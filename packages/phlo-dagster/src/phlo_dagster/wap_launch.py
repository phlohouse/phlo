"""Submit a prepared Write-Audit-Publish launch to Dagster.

The launch itself (staging ref, manifests, reports) is orchestrator-neutral and
lives in :mod:`phlo.orchestrators.wap.launch`.
"""

from __future__ import annotations

from phlo.config_schema import WapConfig
from phlo.orchestrators.wap.launch import WapLaunch, WapLaunchError
from phlo_dagster.operations import MaterializationNotSubmitted, launch_materialize


async def submit_wap_launch(
    launch: WapLaunch,
    *,
    config: WapConfig,
    dagster_url: str,
    asset_key_path: str,
    access_token: str | None = None,
    partition_key: str | None = None,
    extra_tags: dict[str, str] | None = None,
) -> str:
    """Submit a prepared launch and acknowledge its physical identity durably.

    ``extra_tags`` add facts such as who launched the run; the launch's own
    routing tags always win.

    Returns a run ID only after the immutable launch manifest is stored. All
    failures retain the staging ref. An accepted but unrecorded run is carried
    on WapLaunchError so callers can report partial success without resubmitting.
    """
    try:
        result = await launch_materialize(
            dagster_url=dagster_url,
            asset_key_path=asset_key_path,
            job_name=config.job_name,
            repository_location_name=launch.context.location
            if launch.context
            else config.repository_location_name,
            repository_name=config.repository_name,
            access_token=access_token,
            partition_key=partition_key,
            idempotency_key=launch.logical_run_id,
            tags={**(extra_tags or {}), **launch.tags},
        )
    except MaterializationNotSubmitted as exc:
        launch.record_launch_result(status="launch_rejected", error=str(exc))
        raise WapLaunchError(str(exc), rejected=True) from exc
    except Exception as exc:
        launch.record_launch_result(status="launch_ambiguous", error=str(exc))
        raise WapLaunchError(f"WAP launch outcome is ambiguous: {exc}") from exc
    if not result.accepted:
        launch.record_launch_result(status="launch_rejected", error=result.message)
        raise WapLaunchError(result.message, rejected=True)
    if not result.run_id:
        launch.record_launch_result(status="launch_ambiguous", error="Dagster returned no run ID")
        raise WapLaunchError(
            "Dagster accepted the request without a run ID; its outcome is unknown."
        )
    if not launch.record_launch_result(status="launched", dagster_run_id=result.run_id):
        raise WapLaunchError(
            "Dagster accepted the WAP run, but its immutable launch manifest could not be stored. "
            "The branch was retained.",
            run_id=result.run_id,
        )
    return result.run_id
