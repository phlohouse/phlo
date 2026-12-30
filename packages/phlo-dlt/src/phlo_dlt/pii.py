"""DLT adapter for the shared ``pii`` policy: a map step on each selected resource.

The policy itself (actions, key, transforms) lives in :mod:`phlo.ingest_policies`.
DLT sees rows in flight, so the transform is attached before anything is staged.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Any

from phlo.exceptions import PhloConfigError
from phlo.ingest_policies.pii import (
    PII_ACTIONS,
    PII_KEY_NAME,
    REDACTED,
    make_item_transform,
    make_row_transform,
    normalize_pii_policy,
    resolve_pii_key,
)

from phlo_dlt.schema_change import _as_source

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "PII_ACTIONS",
    "PII_KEY_NAME",
    "REDACTED",
    "apply_pii_policy",
    "make_item_transform",
    "make_row_transform",
    "normalize_pii_policy",
    "resolve_pii_key",
]


def apply_pii_policy(
    dlt_source: Any,
    *,
    policy: Mapping[str, str] | None,
    key: bytes | None,
    name: str,
) -> Any:
    """Attach the pseudonymisation map step to every selected resource.

    ``dlt_source`` may be a DLT source, resource or generator. With no policy it is
    returned untouched.
    """
    if not policy:
        return dlt_source
    if key is None:
        raise PhloConfigError(
            message=f"{PII_KEY_NAME} is required for pii hashing",
            suggestions=[f"Set {PII_KEY_NAME} in the project secrets"],
        )
    source = _as_source(dlt_source, name, policy="pii")
    # DLT names columns after its own rule, so "emailAddress" lands in "email_address".
    naming = source.schema.naming
    transform = make_item_transform(
        {naming.normalize_path(column): action for column, action in policy.items()},
        key,
        column_name=lru_cache(maxsize=4096)(naming.normalize_identifier),
    )
    for resource in list(source.resources.selected.values()):
        resource.add_map(transform)
    return source
