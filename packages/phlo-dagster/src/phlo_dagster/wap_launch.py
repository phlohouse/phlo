"""Submit a prepared write-audit-publish launch to Dagster.

The launch itself (staging ref, manifests, reports) is orchestrator-neutral and
lives in :mod:`phlo.orchestrators.wap.launch`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.orchestrators.wap.launch import WapLaunch, WapLaunchError

from phlo_dagster.operations import (
    MaterializationNotSubmitted,
    launch_materialize,
    partition_run_config,
)

if TYPE_CHECKING:
    from phlo.config_schema import WapConfig


async def submit_wap_launch(
    launch: WapLaunch,
    *,
    config: WapConfig,
    dagster_url: str,
    asset_key_path: str | None = None,
    access_token: str | None = None,
    partition_key: str | None = None,
    extra_tags: dict[str, str] | None = None,
    journal_store: Any = None,
) -> str:
    """Submit a prepared launch and acknowledge its physical identity durably.

    ``extra_tags`` add facts such as who launched the run; the launch's own
    routing tags always win. A launch that sealed an asset selection runs
    exactly those assets as one Dagster run; otherwise ``asset_key_path``
    names the one asset.

    Returns a run ID only after the immutable launch manifest is stored. All
    failures retain the staging ref. An accepted but unrecorded run is carried
    on WapLaunchError so callers can report partial success without resubmitting.
    """
    selection: list[str] = [str(key) for key in getattr(launch, "asset_selection", None) or ()]
    if not selection:
        if not asset_key_path:
            raise ValueError("A WAP launch needs an asset or a sealed asset selection")
        selection = [asset_key_path]
    location = launch.context.location if launch.context else config.repository_location_name
    run_config: dict[str, Any] = {}
    if partition_key:
        try:
            run_config = await partition_run_config(
                dagster_url=dagster_url,
                job_name=config.job_name,
                partition_key=partition_key,
                asset_selection=selection,
                repository_location_name=location,
                repository_name=config.repository_name,
                access_token=access_token,
            )
        except Exception as exc:
            # Nothing was submitted: the launch is refused, not ambiguous.
            message = f"Could not read the partition's run configuration: {exc}"
            launch.record_launch_result(status="launch_rejected", error=message)
            raise WapLaunchError(message, rejected=True) from exc
    try:
        result = await launch_materialize(
            dagster_url=dagster_url,
            asset_key_path=selection[0],
            asset_selection=selection,
            journal_store=journal_store,
            job_name=config.job_name,
            repository_location_name=location,
            repository_name=config.repository_name,
            access_token=access_token,
            partition_key=partition_key,
            run_config=run_config,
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
