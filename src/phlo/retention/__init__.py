"""Opt-in data retention: a ``retention`` policy argument enforced by the table store.

Policies are declared on ingestion decorators, dbt models or in ``phlo.yaml``,
validated once here and enforced through the table-store capability that
declares it can (``supports_row_delete`` / ``supports_snapshot_expiry``).
Default off: with nothing configured nothing is deleted.
"""

from phlo.retention.collect import TablePolicy, collect_policies
from phlo.retention.enforce import (
    Enforcer,
    RetentionReport,
    TableOutcome,
    resolve_enforcer,
    run_retention,
)
from phlo.retention.policy import (
    RETENTION_METADATA_KEY,
    RetentionPolicy,
    format_duration,
    normalize_retention,
    parse_duration,
    retention_metadata,
)

__all__ = [
    "RETENTION_METADATA_KEY",
    "Enforcer",
    "RetentionPolicy",
    "RetentionReport",
    "TableOutcome",
    "TablePolicy",
    "collect_policies",
    "format_duration",
    "normalize_retention",
    "parse_duration",
    "resolve_enforcer",
    "retention_metadata",
    "run_retention",
]
