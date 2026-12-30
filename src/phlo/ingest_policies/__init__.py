"""Engine-agnostic ingestion policies (``pii``, ``on_schema_change``, ``approve``,
``change_tracking``, ``rejected_rows``).

Policies are arguments on an ingestion decorator and are implemented here, once.
Each ingestion engine declares an :class:`~phlo.capabilities.IngestionSupport`; its
decorator passes the declaration to :func:`resolve_ingest_policies`, which accepts
the policies the declaration allows and refuses the rest with an error built from
the declaration itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phlo.capabilities.change_merge import ChangeMergePolicy
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies.pii import (
    PII_KEY_NAME,
    REDACTED,
    make_item_transform,
    normalize_pii_policy,
    resolve_pii_key,
)
from phlo.ingest_policies.rejected_rows import RejectedRowsPolicy
from phlo.ingest_policies.schema_change import (
    ON_SCHEMA_CHANGE_VALUES,
    OnSchemaChange,
    SchemaChangeError,
    StorePolicy,
    apply_arrow_schema_change,
    resolve_store_schema_policy,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from phlo.capabilities.support import IngestionSupport

__all__ = [
    "ON_SCHEMA_CHANGE_VALUES",
    "PII_KEY_NAME",
    "REDACTED",
    "IngestPolicies",
    "OnSchemaChange",
    "RejectedRowsPolicy",
    "SchemaChangeError",
    "StorePolicy",
    "apply_arrow_policies",
    "apply_arrow_schema_change",
    "make_item_transform",
    "normalize_pii_policy",
    "resolve_ingest_policies",
    "resolve_pii_key",
    "resolve_store_schema_policy",
]


@dataclass(frozen=True)
class IngestPolicies:
    """Validated ingestion policies plus the table-store schema policy they imply."""

    pii: dict[str, str] | None
    on_schema_change: str | None
    schema_policy: StorePolicy
    change_tracking: ChangeMergePolicy | None = None
    rejected_rows: RejectedRowsPolicy | None = None

    @property
    def active(self) -> bool:
        """Whether any ingestion policy was requested."""
        return (
            self.pii is not None
            or self.on_schema_change is not None
            or self.change_tracking is not None
            or self.rejected_rows is not None
        )


def _providers_that_can(exclude: str) -> list[str]:
    try:
        from phlo.plugins.discovery._plugin_loading import discover_plugins
        from phlo.plugins.discovery.registry import get_global_registry

        discover_plugins(plugin_type="ingestion_provider", auto_register=True)
        registry = get_global_registry()
        names = registry.list("ingestion_provider")
        return sorted(
            name
            for name in names
            if name != exclude
            and getattr(
                getattr(registry.get("ingestion_provider", name), "ingestion_support", None),
                "can_apply_policies",
                False,
            )
        )
    except Exception:
        return []


def resolve_ingest_policies(
    *,
    provider: str,
    support: IngestionSupport,
    pii: Mapping[str, str] | None = None,
    on_schema_change: str | None = None,
    schema_policy: StorePolicy = "strict",
    schemas: tuple[Any, ...] = (),
    unique_key: str | list[str] | tuple[str, ...] | None = None,
    approve: bool = False,
    change_tracking: bool | Mapping[str, Any] | None = None,
    rejected_rows: bool | Mapping[str, Any] | None = None,
) -> IngestPolicies:
    """Validate the requested policies against the engine's declared support.

    With no policy set this returns the inputs unchanged. Otherwise it
    raises PhloConfigError when ``support`` says phlo cannot apply row policies,
    naming the declaration and the installed engines that can. ``approve`` is
    checked the same way: an engine that moves rows straight to their
    destination writes past the WAP candidate, so there is nothing to hold.
    """
    requested = [
        name
        for name, value in (
            ("pii", pii),
            ("on_schema_change", on_schema_change),
            ("approve", approve or None),
            # An empty mapping still asks for change detection; only False is "off".
            ("change_tracking", None if change_tracking is False else change_tracking),
            ("rejected_rows", None if rejected_rows is False else rejected_rows),
        )
        if value is not None
    ]
    if requested and not support.can_apply_policies:
        alternatives = _providers_that_can(provider)
        raise PhloConfigError(
            message=(
                f"{provider} declares ingestion policy application "
                f"{support.policy_application!r}: phlo never sees its rows before they reach "
                f"the destination, so {' and '.join(requested)} cannot be applied"
            ),
            suggestions=[
                f"Remove {' and '.join(requested)} from this {provider} asset",
                *(
                    [f"Use an ingestion engine that can apply them: {', '.join(alternatives)}"]
                    if alternatives
                    else []
                ),
            ],
        )
    tracking = _change_tracking(change_tracking, unique_key)
    rejected = RejectedRowsPolicy.from_argument(rejected_rows)
    if rejected is not None and tracking is not None and tracking.soft_delete:
        raise PhloConfigError(
            message=(
                "rejected_rows cannot be used with change_tracking soft_delete: a rejected row "
                "would look like one the source no longer has, and be marked as deleted"
            ),
            suggestions=["Remove soft_delete or rejected_rows"],
        )
    return IngestPolicies(
        pii=normalize_pii_policy(pii, schemas=schemas, unique_key=unique_key),
        on_schema_change=on_schema_change,
        schema_policy=resolve_store_schema_policy(on_schema_change, schema_policy),
        change_tracking=tracking,
        rejected_rows=rejected,
    )


def _change_tracking(
    value: bool | Mapping[str, Any] | None, unique_key: str | list[str] | tuple[str, ...] | None
) -> ChangeMergePolicy | None:
    policy = ChangeMergePolicy.from_argument(value)
    if policy is None:
        return None
    keys = [unique_key] if isinstance(unique_key, str) else list(unique_key or ())
    if len(keys) != 1:
        raise PhloConfigError(
            message="change_tracking compares rows by one key column",
            suggestions=["Give the asset a single-column unique key"],
        )
    return policy


def apply_arrow_policies(
    table: Any,
    policies: IngestPolicies,
    *,
    known_schema: Any,
    table_name: str,
    key: bytes | None,
) -> Any:
    """Apply ``pii`` then ``on_schema_change`` to a staged Arrow table.

    ``pii`` runs first so a column it drops or retypes is judged as it will be stored,
    matching DLT where the row transform precedes the schema contract. Raises: SchemaChangeError under ``freeze``; PhloConfigError when
    ``pii`` is set without a key.
    """
    if policies.pii:
        if key is None:
            raise PhloConfigError(
                message=f"{PII_KEY_NAME} is required for pii hashing",
                suggestions=[f"Set {PII_KEY_NAME} in the project secrets"],
            )
        table = make_item_transform(policies.pii, key)(table)
    if policies.on_schema_change is not None:
        table = apply_arrow_schema_change(
            table, known_schema, mode=policies.on_schema_change, table_name=table_name
        )
    return table
