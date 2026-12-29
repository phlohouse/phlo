"""Pandera's ``quality_backend`` capability: builds, and describes, its checks by neutral kind.

Consumers (quality plugins, API audits, catalogue sync) resolve the capability and
never import this package, so any backend that implements the same protocol works.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.capabilities import QualityBackendSpec, QualityCheckDescription

if TYPE_CHECKING:
    from phlo_pandera.checks import QualityCheck


def _factories() -> dict[str, type[QualityCheck]]:
    """Return the check class of each kind.

    Loaded here, because the checks need pandas and Pandera, and every process
    that looks for capabilities registers this backend.
    """
    from phlo_pandera.checks import (
        CountCheck,
        FreshnessCheck,
        NullCheck,
        RangeCheck,
        UniqueCheck,
    )
    from phlo_pandera.checks_extra import CustomSQLCheck, SchemaCheck

    return {
        "not_null": NullCheck,
        "unique": UniqueCheck,
        "range": RangeCheck,
        "freshness": FreshnessCheck,
        "count": CountCheck,
        "custom_sql": CustomSQLCheck,
        "schema": SchemaCheck,
    }


class PanderaQualityBackend:
    """Quality backend over the Pandera check classes."""

    def create_check(self, kind: str, **parameters: Any) -> QualityCheck:
        """Return the check for ``kind``; the keywords are that kind's settings."""
        factories = _factories()
        factory = factories.get(kind)
        if factory is None:
            raise ValueError(
                f"Unsupported quality check kind {kind!r}; supported: {sorted(factories)}"
            )
        return factory(**parameters)

    def describe_check(self, check: Any) -> QualityCheckDescription | None:
        """Describe a check built by this backend, or None for foreign objects."""
        from phlo_pandera.checks import (
            CountCheck,
            FreshnessCheck,
            NullCheck,
            QualityCheck,
            RangeCheck,
            UniqueCheck,
        )
        from phlo_pandera.checks_extra import CustomSQLCheck, SchemaCheck

        if isinstance(check, NullCheck):
            return QualityCheckDescription(
                "not_null", tuple(check.columns), {"allow_threshold": check.allow_threshold}
            )
        if isinstance(check, UniqueCheck):
            return QualityCheckDescription(
                "unique", tuple(check.columns), {"allow_threshold": check.allow_threshold}
            )
        if isinstance(check, RangeCheck):
            return QualityCheckDescription(
                "range",
                (check.column,),
                {
                    "min_value": check.min_value,
                    "max_value": check.max_value,
                    "allow_threshold": check.allow_threshold,
                },
            )
        if isinstance(check, FreshnessCheck):
            return QualityCheckDescription(
                "freshness",
                (check.timestamp_column,),
                {"max_age_hours": check.max_age_hours},
            )
        if isinstance(check, CountCheck):
            return QualityCheckDescription(
                "count", (), {"min_rows": check.min_rows, "max_rows": check.max_rows}
            )
        if isinstance(check, CustomSQLCheck):
            return QualityCheckDescription("custom_sql", (), {"sql": check.sql}, name=check.name_)
        if isinstance(check, SchemaCheck):
            return QualityCheckDescription("schema")
        if isinstance(check, QualityCheck):
            return QualityCheckDescription("other", name=type(check).__name__)
        return None


def get_quality_backends() -> list[QualityBackendSpec]:
    """Return the Pandera quality backend capability spec."""
    return [QualityBackendSpec(name="pandera", provider=PanderaQualityBackend())]
