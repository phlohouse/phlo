"""Run-time rules every orchestrator adapter applies before and while an asset runs.

The rules are about phlo's policies, not about any orchestrator: an isolated
write may only target its reviewed reference, an ``approve=True`` asset may only
publish through a WAP candidate, and an error that no retry can fix must not
burn the asset's retries. Adapters call these helpers and translate the result
into their own failure types, so the Dagster and Airflow adapters enforce the
same policy from one place.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from phlo.capabilities.asset_roles import supports_private_run
from phlo.capabilities.refs import is_try_ref
from phlo.capabilities.specs import AssetSpec, MaterializeResult
from phlo.capabilities.write_scope import table_write_scope
from phlo.exceptions import PhloConfigError, non_retryable_cause, retry_refusal
from phlo.wap_approval import requires_approval

if TYPE_CHECKING:
    from phlo.capabilities.runtime import RuntimeContext


class NonRetryableRunError(RuntimeError):
    """An asset run failed with an error that a retry would only repeat.

    ``cause`` is the error in the chain that stops the retry and ``reason`` says
    why, in words a person reading the run can act on.
    """

    def __init__(self, cause: BaseException, reason: str) -> None:
        super().__init__(f"{type(cause).__name__}: {cause} (not retried: {reason})")
        self.cause = cause
        self.reason = reason


def verify_private_run(spec: AssetSpec, ref: str | None) -> bool:
    """Whether this run is on a private copy (``phlo try``); refuses one that may not be.

    A try is never published, so nothing about promotion or approval applies to
    it. The asset must keep to the run's ref, or it would write the live
    tables. A run tag is anyone's to set, so the ref alone does not make a try:
    only the process that phlo starts for one says it is.
    """
    if not is_try_ref(ref):
        return False
    from phlo.config.process import get_process_settings

    if not get_process_settings().phlo_private_run:
        raise PhloConfigError(
            message=f"{spec.key} can build on a private copy only through `phlo try run`"
        )
    if not supports_private_run(spec):
        raise PhloConfigError(message=f"{spec.key} cannot run on a private copy of the lakehouse")
    return True


def verify_isolated_write(spec: AssetSpec, tags: Mapping[str, str]) -> bool:
    """Validate a source-owned isolated write; True when this run is one.

    A custom deployed primary reference is as protected as main, so the full
    configured environment map is resolved before an isolated-write declaration
    is trusted. Missing or invalid configuration fails closed.
    """
    isolation = spec.run.isolated_write if spec.run else None
    if isolation is None:
        return False
    from phlo.config.project import get_environment_targets

    protected_refs = {target.nessie_ref for target in get_environment_targets().values()}
    if (
        isolation.ref in protected_refs
        or tags.get("phlo/ref") != isolation.ref
        or tags.get("phlo/actor") != isolation.actor
        or any(key.startswith("phlo/wap") for key in tags)
    ):
        raise PhloConfigError(
            message="This load may only write to its reviewed private copy, and does not go live by itself."
        )
    return True


def refuse_unapproved_publish(spec: AssetSpec) -> None:
    """Refuse an ``approve=True`` asset in a run that is not a WAP run.

    Without a WAP candidate there is nothing to hold for approval: the write
    would publish directly. The refusal comes before the asset runs.
    """
    if not requires_approval(spec.tags):
        return
    raise PhloConfigError(
        message=(
            f"{spec.key} is declared with approve=True, so it can only go live "
            "after a person approves its private copy, and this run is not a WAP run."
        ),
        suggestions=[
            "Set wap.enabled: true in phlo.yaml and launch with phlo run",
            "Or remove approve=True from this asset",
        ],
    )


def run_asset_function(
    spec: AssetSpec,
    runtime: RuntimeContext,
    *,
    passthrough: tuple[type[BaseException], ...] = (),
    collected: list[Any] | None = None,
) -> list[Any] | None:
    """Run ``spec``'s function and return its results (None when it reports nothing).

    An error a retry cannot fix is raised as :class:`NonRetryableRunError` when
    the asset has retries, so the adapter can fail it without using them.
    Errors of a ``passthrough`` type (an orchestrator's own failure type, which
    already says whether to retry) are raised unchanged.

    ``collected`` receives each result as it is reported. A function that
    raises may have reported its checks first (a contract that failed), so the
    adapter can still record what is in it.
    """
    if spec.run is None:
        return None
    reported: list[Any] = [] if collected is None else collected
    try:
        # A run function may be a generator that fails while it is consumed.
        # Table stores that label their commits read the asset run from here.
        with table_write_scope(
            asset_key=spec.key,
            partition_key=_runtime_value(runtime, "partition_key"),
            run_id=_runtime_value(runtime, "run_id"),
        ):
            results = spec.run.fn(runtime)
            if results is None:
                return None
            reported.extend(results)
            return reported
    except passthrough:
        raise
    except Exception as error:
        cause = non_retryable_cause(error) if spec.run.max_retries else None
        if cause is None:
            raise
        raise NonRetryableRunError(cause, retry_refusal(cause)) from error


def failure_detail(metadata: Mapping[str, Any] | None) -> str | None:
    """Find the provider's error text in a failed result's metadata (one level deep)."""
    if not metadata:
        return None
    for value in (metadata, *(v for v in metadata.values() if isinstance(v, Mapping))):
        for key in ("error", "error_message", "message"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip()
    return None


def measured_work(results: Iterable[Any]) -> dict[str, float]:
    """How long a grouped build says one asset took, as step attributes.

    The step that reports the asset starts after the build ended, so its own
    span says nothing about the work.
    """
    for result in results:
        if isinstance(result, MaterializeResult):
            took = result.metadata.get("transform_duration_ms")
            if isinstance(took, (int, float)) and took > 0:
                return {"work_ms": took}
    return {}


def run_group_function(group: Any, runtime: RuntimeContext, selected: frozenset[str]) -> Any:
    """Run a run group's function for ``selected`` with the run known to its table writes.

    The partition and run label every write as in :func:`run_asset_function`;
    the asset is named only when the group runs one asset.
    """
    only = next(iter(selected)) if len(selected) == 1 else None
    with table_write_scope(
        asset_key=only,
        partition_key=_runtime_value(runtime, "partition_key"),
        run_id=_runtime_value(runtime, "run_id"),
    ):
        return group.fn(runtime, selected)


def _runtime_value(runtime: RuntimeContext, name: str) -> str | None:
    """Read a label for table writes; a runtime that cannot tell gives none."""
    try:
        value = getattr(runtime, name, None)
    except Exception:  # noqa: BLE001  # reason: labels are descriptive, never required
        return None
    return str(value) if value else None
