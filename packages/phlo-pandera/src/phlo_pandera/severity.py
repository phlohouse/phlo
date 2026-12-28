"""Severity mapping utilities for quality checks.

Maps quality-check results to severities consumed by orchestration: omitted
for passes, ``warn`` for non-blocking failures, and ``error`` for blocking
failures. A schema contract is blocking unless its check says otherwise; quality
checks also use configurable warn thresholds; dbt tests use tags and test types.

Example:
    ```python
    from phlo_pandera.severity import severity_for_quality_check

    # Determine severity based on failure rate
    severity = severity_for_quality_check(
        passed=False,
        failure_fraction=0.15,  # 15% of rows failed
        warn_threshold=0.10,     # Warn threshold is 10%
        blocking=True,
    )
    # Returns: "error" (exceeds warn threshold)

    # Below warn threshold
    severity = severity_for_quality_check(
        passed=False,
        failure_fraction=0.05,  # 5% of rows failed
        warn_threshold=0.10,     # Warn threshold is 10%
        blocking=True,
    )
    # Returns: "warn"
    ```

See Also:
    - ``contract.py``: Quality check contract definitions
    - ``decorator.py``: ``@phlo_pandera`` which uses these severity mappings
"""

from __future__ import annotations


def severity_for_pandera_contract(*, passed: bool, blocking: bool = True) -> str | None:
    """Map a Pandera contract evaluation to severity: None on pass, else error.

    A check that is declared not to block gives a warning.

    Example:
        ```python
        severity_for_pandera_contract(passed=True)
        # Returns: None

        severity_for_pandera_contract(passed=False)
        # Returns: "error"
        ```
    """

    if passed:
        return None
    return "error" if blocking else "warn"


def severity_for_quality_check(
    *, passed: bool, failure_fraction: float, warn_threshold: float, blocking: bool
) -> str | None:
    """Map a quality-check outcome to None, warn, or error.

    A pass returns None. A failure is ``warn`` when the check does not block,
    or when the share of bad rows is at or below a positive ``warn_threshold``;
    any other failure is ``error``.

    Example:
        ```python
        # Passed check
        severity_for_quality_check(
            passed=True, failure_fraction=0.0, warn_threshold=0.1, blocking=True
        )
        # Returns: None

        # Failed but within warn threshold
        severity_for_quality_check(
            passed=False, failure_fraction=0.05, warn_threshold=0.1, blocking=True
        )
        # Returns: "warn"

        # Failed and exceeds warn threshold
        severity_for_quality_check(
            passed=False, failure_fraction=0.15, warn_threshold=0.1, blocking=True
        )
        # Returns: "error"
        ```
    """

    if passed:
        return None
    if not blocking or 0 < failure_fraction <= warn_threshold:
        return "warn"
    return "error"
