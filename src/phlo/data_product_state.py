"""Where the state of a project's data products is kept, and the rules for changing it.

:class:`SettingsDataProductStateStore` has all the rules. It works on one record of
a settings store, and that store is the only thing that differs:

- ``durable`` (default): the file of :mod:`phlo.project_records` in a project
  without containers, unless ``capabilities.defaults`` in phlo.yaml names a
  ``data_product_state_store``. In other projects the store that an installed package
  registers under ``data_product_state_store``, such as PostgreSQL. With none
  registered this fails closed with guidance.
- ``memory`` (explicit test mode): a process-local store. It is never selected
  by default, is not durable and shares no state across processes.

The mode is fixed by ``PHLO_DATA_PRODUCT_STATE_STORE`` (``durable`` | ``memory``)
or an explicit ``mode`` argument. This module is deliberately outside
:mod:`phlo.data_product` so the neutral data product core keeps its stdlib-only import
boundary.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.config.process import get_process_settings
from phlo.data_product.models import (
    DATA_PRODUCT_STATE_SCHEMA_VERSION,
    CandidateRecord,
    DataProductRecord,
    DataProductStateRecord,
    TransitionAuditEvent,
    is_candidate_product_id,
)
from phlo.data_product.store import (
    PIPELINE_NAMESPACE_PREFIX,
    CommittedAction,
    DataProductStateStore,
    StoreWrite,
    StoreWriteResult,
    StoreWriteStatus,
    state_store_namespace,
)
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import (
    InMemorySettingsService,
    SettingsScope,
    SettingsStore,
    StorageCorruptionError,
)
from phlo.project_records import FileSettingsStore, keeps_records_in_a_file

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = get_logger(__name__)

MODE_DURABLE = "durable"
MODE_MEMORY = "memory"
MODE_ENV_VAR = "PHLO_DATA_PRODUCT_STATE_STORE"


class DataProductStoreResolutionError(RuntimeError):
    """Raised when no durable data product state store capability is registered."""


def resolve_store_mode(explicit: str | None = None) -> str:
    """Return the effective store mode: explicit argument, env, or ``durable``."""
    mode = explicit or get_process_settings().phlo_data_product_state_store or MODE_DURABLE
    if mode not in {MODE_DURABLE, MODE_MEMORY}:
        raise ValueError(
            f"Unknown data product state store mode {mode!r}; expected {MODE_DURABLE!r} or {MODE_MEMORY!r}."
        )
    return mode


def resolve_data_product_state_store(
    project_root: str,
    *,
    mode: str | None = None,
) -> DataProductStateStore:
    """Resolve the store for one project in the effective mode."""
    mode = resolve_store_mode(mode)
    if mode == MODE_MEMORY:
        return memory_store()
    from phlo.capabilities.resolver import configured_capability_name, resolve_capability

    root = Path(project_root)
    if configured_capability_name("data_product_state_store") is None and keeps_records_in_a_file(
        root
    ):
        return SettingsDataProductStateStore(
            # One project per file, so the project's folder can be moved.
            FileSettingsStore(root),
            namespace=f"{PIPELINE_NAMESPACE_PREFIX}project",
        )
    result = resolve_capability("data_product_state_store")
    if result is None:
        raise DataProductStoreResolutionError(
            "No durable data product state store is registered. Install a package "
            "(phlo-postgres) or set PHLO_DATA_PRODUCT_STATE_STORE=memory for the "
            "explicit test mode."
        )
    factory = result.provider
    return factory.store(project_root)


def new_memory_store() -> SettingsDataProductStateStore:
    """Return an empty store that lives as long as the process."""
    return SettingsDataProductStateStore(
        InMemorySettingsService(), namespace=f"{PIPELINE_NAMESPACE_PREFIX}memory"
    )


def memory_store() -> SettingsDataProductStateStore:
    """Return the process-local memory-mode store singleton (explicit test mode)."""
    global _memory_store
    if _memory_store is None:
        _memory_store = new_memory_store()
    return _memory_store


_memory_store: SettingsDataProductStateStore | None = None


def reset_memory_store() -> None:
    """Clear the memory-mode singleton (test helper)."""
    global _memory_store
    _memory_store = None


class SettingsDataProductStateStore:
    """Data product state store over one record of a transactional settings store.

    ``settings_store`` is any neutral :class:`SettingsStore` implementation
    (resolved through the ``settings_store`` capability); this class adds the
    compare-and-set semantics for data products on top of its
    serialized ``mutate`` transaction. One instance is bound to one project's
    namespace via :meth:`DataProductStateStoreProvider.store`.
    """

    def __init__(self, settings_store: SettingsStore, namespace: str) -> None:
        self._settings = settings_store
        self._namespace = namespace

    # -- Reads ------------------------------------------------------------

    def load(self, product_id: str) -> DataProductStateRecord | None:
        state = self._read_state()
        return _payload_record(state["records"].get(product_id))

    def committed_action(self, product_id: str, action_id: str) -> CommittedAction | None:
        entry = self._read_state()["actions"].get(product_id, {}).get(action_id)
        return CommittedAction(**entry) if entry else None

    def review_config(self) -> dict[str, Any]:
        """Return the review configuration of the data products."""
        return dict(self._read_state()["config"])

    def audit_events(self) -> tuple[TransitionAuditEvent, ...]:
        """Return the append-only audit stream, oldest first."""
        return tuple(TransitionAuditEvent(**event) for event in self._read_state()["audit"])

    # -- Compare-and-set ----------------------------------------------------

    def compare_and_set(
        self,
        *,
        resource_id: str,
        writes: tuple[StoreWrite, ...],
        action_id: str,
        action: str,
        fingerprint: str,
    ) -> StoreWriteResult:
        def apply(state: dict[str, Any] | None) -> dict[str, Any]:
            current = _validated_state(state)
            committed = current["actions"].get(resource_id, {}).get(action_id)
            if committed is not None:
                if committed["fingerprint"] == fingerprint:
                    self._result = StoreWriteResult(
                        status=StoreWriteStatus.REPLAYED,
                        records=tuple(
                            record
                            for record in (
                                _payload_record(current["records"].get(w.record_id)) for w in writes
                            )
                            if record is not None
                        ),
                        committed_fingerprint=committed["fingerprint"],
                        detail="Transition already committed; replaying the stored outcome.",
                    )
                    return current
                self._result = StoreWriteResult(
                    status=StoreWriteStatus.ACTION_CONFLICT,
                    detail=(
                        f"action_id {action_id!r} was already committed with a different request."
                    ),
                )
                return current

            for write in writes:
                existing = current["records"].get(write.record_id)
                existing_record = _payload_record(existing) if existing else None
                current_state = existing_record.current_state if existing_record else "open"
                if current_state != write.expected_state:
                    self._result = StoreWriteResult(
                        status=StoreWriteStatus.PRECONDITION_FAILED,
                        detail=(
                            f"{write.record_id} moved from {write.expected_state!r} "
                            f"to {current_state!r}"
                        ),
                    )
                    return current

            next_state = _copy_state(current)
            for write in writes:
                next_state["records"][write.record_id] = write.next_record.to_read_model()
            next_state["actions"].setdefault(resource_id, {})[action_id] = {
                "action_id": action_id,
                "resource_id": resource_id,
                "action": action,
                "fingerprint": fingerprint,
                "outcome_status": StoreWriteStatus.COMMITTED.value,
                "after_state": _record_state(writes[-1].next_record),
            }
            self._result = StoreWriteResult(
                status=StoreWriteStatus.COMMITTED,
                records=tuple(w.next_record for w in writes),
                committed_fingerprint=fingerprint,
                detail=f"{action!r} committed for {resource_id}.",
            )
            return next_state

        self._mutate(apply)
        return self._result

    def append_audit(self, event: TransitionAuditEvent) -> None:
        def apply(state: dict[str, Any] | None) -> dict[str, Any]:
            current = _validated_state(state)
            next_state = _copy_state(current)
            next_state["audit"].append(event.to_read_model())
            return next_state

        self._mutate(apply)

    def write_review_config(
        self,
        *,
        config: Mapping[str, Any],
        actor: str | None = None,
        scope: str | None = None,
    ) -> None:
        """Persist the review configuration atomically with an audit event."""

        def apply(state: dict[str, Any] | None) -> dict[str, Any]:
            current = _validated_state(state)
            next_state = _copy_state(current)
            next_state["config"] = dict(config)
            next_state["audit"].append(
                TransitionAuditEvent(
                    actor=actor,
                    scope=scope,
                    action_id=f"review-config-{len(next_state['audit'])}",
                    resource_id="config",
                    action="write-review-config",
                    before_state=None,
                    after_state="updated",
                    outcome="committed",
                    detail="Updated the data product review configuration.",
                ).to_read_model()
            )
            return next_state

        self._mutate(apply)

    _result: StoreWriteResult

    def _read_state(self) -> dict[str, Any]:
        record = self._settings.get(SettingsScope.GLOBAL, self._namespace)
        return _validated_state(record.settings if record else None)

    def _mutate(self, apply) -> None:
        self._settings.mutate(SettingsScope.GLOBAL, self._namespace, apply)


def _validated_state(state: dict[str, Any] | None) -> dict[str, Any]:
    if state is None:
        return _empty_state()
    if state.get("schema_version") != STATE_SCHEMA_VERSION:
        logger.error("data_product_state_corrupt", location="schema_version")
        raise StorageCorruptionError("Data product durable state is unavailable")
    for key, kind in (
        ("records", dict),
        ("actions", dict),
        ("audit", list),
        ("config", dict),
    ):
        if not isinstance(state.get(key), kind):
            logger.error("data_product_state_corrupt", location=key)
            raise StorageCorruptionError("Data product durable state is unavailable")
    return state


def _copy_state(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": state["schema_version"],
        "records": dict(state["records"]),
        "actions": {key: dict(value) for key, value in state["actions"].items()},
        "audit": list(state["audit"]),
        "config": dict(state["config"]),
    }


def _empty_state() -> dict[str, Any]:
    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "records": {},
        "actions": {},
        "audit": [],
        "config": {},
    }


def _record_state(record: DataProductStateRecord) -> str:
    """Return the state string a compare-and-set compares for one record."""
    return record.current_state


def _payload_record(payload: dict[str, Any] | None) -> DataProductStateRecord | None:
    """Rebuild one typed record from its stored read model, or None."""
    if not payload:
        return None
    try:
        product_id = payload["product_id"]
        if is_candidate_product_id(product_id):
            return CandidateRecord(**payload)
        return DataProductRecord(**payload)
    except (KeyError, TypeError, ValueError) as exc:
        logger.error("data_product_state_corrupt", location="record_payload", error=str(exc))
        raise StorageCorruptionError("Data product durable state is unavailable") from exc


STATE_SCHEMA_VERSION = DATA_PRODUCT_STATE_SCHEMA_VERSION

__all__ = [
    "MODE_DURABLE",
    "MODE_ENV_VAR",
    "MODE_MEMORY",
    "DataProductStoreResolutionError",
    "SettingsDataProductStateStore",
    "memory_store",
    "new_memory_store",
    "reset_memory_store",
    "resolve_data_product_state_store",
    "resolve_store_mode",
    "state_store_namespace",
]
