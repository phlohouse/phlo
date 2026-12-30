"""dbt evidence ownership and conversion to phlo asset outcomes.

This module provides utilities for extracting dbt test results from run results
and converting them into phlo's check and materialization results. It owns test
identity, severity, and per-node evidence requirements for single and grouped runs.

Example:
    >>> from phlo_dbt.asset_checks import extract_dbt_asset_checks
    >>> from phlo_dbt.translator import DbtSpecTranslator
    >>> checks = extract_dbt_asset_checks(
    ...     run_results=run_results_data,
    ...     manifest=manifest_data,
    ...     translator=DbtSpecTranslator(),
    ...     partition_key="2024-01-01"
    ... )
    >>> for check in checks:
    ...     print(f"{check.check_name}: {'PASS' if check.passed else 'FAIL'}")

"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phlo.capabilities import AssetCheckSpec, CheckResult, MaterializeResult, RuntimeContext
from phlo.capabilities.full_refresh import is_full_refresh
from phlo.config.env import resolve_project_root
from phlo.failed_rows import failed_rows, rows_text
from phlo.logging import get_logger

from phlo_dbt.seeds import UNCHANGED_SEED_STATUS

if TYPE_CHECKING:
    from phlo_dbt.translator import DbtSpecTranslator

logger = get_logger(__name__)


def dbt_asset_outcomes(
    run_results: Mapping[str, Any] | None,
    manifest: Mapping[str, Any],
    *,
    selected: frozenset[str],
    translator: DbtSpecTranslator,
    runtime: RuntimeContext,
    target: str,
    error: str | None,
    unchanged: frozenset[str] = frozenset(),
) -> dict[str, list[MaterializeResult | CheckResult]]:
    """Attribute node evidence to selected assets, independently of invocation success.

    ``unchanged`` names seeds (by unique id) left out of the build because their
    last load still matches: they succeed with dbt status ``unchanged`` and their
    tests, which did run, decide the outcome as usual.

    Manifest test IDs, resolved with the same ownership rules as declared checks,
    must be present in this invocation. Skipped nodes produce no materialization
    or check, warnings remain non-fatal, and a failed sibling cannot hide a
    successful node. Invocation errors supply diagnostics, not per-node status.
    """
    if run_results is None:
        logger.warning("dbt_asset_check_results_unavailable")
    payload = run_results or {}
    by_id = {item["unique_id"]: item for item in payload.get("results", [])}
    nodes = _manifest_nodes(manifest)
    tests_by_asset: dict[str, list[str]] = {}
    for test_id, props in nodes.items():
        if not test_id.startswith("test.") or not isinstance(props, Mapping):
            continue
        resolved = _resolve_dbt_test(manifest, test_id, props, translator)
        if resolved is not None and not resolved.of_source:
            tests_by_asset.setdefault(resolved.asset_key, []).append(test_id)
    unit_tests_by_asset = {
        key: [unique_id for unique_id, _ in tests]
        for key, tests in _unit_tests_by_asset(manifest, translator).items()
    }
    checks = extract_dbt_asset_checks(
        payload, manifest, translator=translator, partition_key=runtime.partition_key
    )
    outcomes: dict[str, list[MaterializeResult | CheckResult]] = {}
    for uid, props in nodes.items():
        if not isinstance(props, Mapping) or props.get("resource_type") not in {
            "model",
            "seed",
            "snapshot",
        }:
            continue
        try:
            key = translator.get_asset_key(props)
        except Exception:
            # Discovery omits nodes whose asset keys cannot be translated.
            continue
        if key not in selected:
            continue
        node = by_id.get(uid, {})
        if uid in unchanged and not node:
            node = {"status": "success", "dbt_status": UNCHANGED_SEED_STATUS}
        elif not node and run_results is not None and _is_ephemeral(props):
            # dbt reports nothing for it: its SQL runs inside the models that read it.
            node = {"status": "success", "dbt_status": "ephemeral"}
        failed_unit_tests = [
            by_id[test_id]
            for test_id in unit_tests_by_asset.get(key, [])
            if by_id.get(test_id, {}).get("status") in {"fail", "error", "runtime error"}
        ]
        if failed_unit_tests:
            # dbt skips a model whose unit test failed; report it as failed.
            node = {
                **node,
                "status": "error",
                "message": "; ".join(
                    f"dbt unit test {result['unique_id'].rsplit('.', 1)[-1]} failed: "
                    f"{_ANSI.sub('', str(result.get('message') or result.get('status'))).strip()}"
                    for result in failed_unit_tests
                ),
            }
        elif node.get("status") in {"skip", "skipped"}:
            continue
        test_ids = tests_by_asset.get(key, [])
        owned = [
            check
            for check in checks
            if check.metadata["test_unique_id"] in test_ids
            and check.metadata.get("status") not in {"skip", "skipped"}
        ]
        missing_tests = [test_id for test_id in test_ids if test_id not in by_id]
        failed = (
            node.get("status") != "success"
            or bool(missing_tests)
            or any(
                check.metadata.get("status") in {"fail", "error", "runtime error"}
                or (check.metadata.get("status") == "warn" and check.severity == "error")
                for check in owned
            )
        )
        status = "failure" if failed else "success"
        reason = _failure_text(node, owned, missing_tests) or error if failed else None
        if reason and _seed_not_loaded(props, node) and not is_full_refresh(runtime.tags, key):
            first, *rest = reason.splitlines()
            advice = (
                "If the columns of the file changed, replace the table with "
                f"`phlo run {key} --full-refresh`"
            )
            reason = "\n".join([f"{first} {advice}", *rest])
        outcomes[key] = [
            *owned,
            MaterializeResult(
                status=status,
                metadata={
                    "model": props["name"],
                    "dbt_target": target,
                    "dbt_status": node.get("dbt_status") or node.get("status", "missing"),
                    "dbt_metadata": {
                        "invocation_id": payload.get("metadata", {}).get("invocation_id"),
                        "error": reason,
                        "missing_tests": missing_tests,
                    },
                    "transform_status": status,
                    "transform_run_id": runtime.run_id,
                    **_rows_written(node),
                    "transform_duration_ms": round(float(node.get("execution_time", 0)) * 1000),
                    "transform_counts": {
                        "passed": sum(check.passed for check in owned),
                        "failed": sum(not check.passed for check in owned),
                    },
                },
            ),
        ]
    return outcomes


def _is_ephemeral(props: Mapping[str, Any]) -> bool:
    config = props.get("config")
    return isinstance(config, Mapping) and config.get("materialized") == "ephemeral"


def _seed_not_loaded(props: Mapping[str, Any], node: Mapping[str, Any]) -> bool:
    return props.get("resource_type") == "seed" and node.get("status") in {"error", "runtime error"}


def _rows_written(node: Mapping[str, Any]) -> dict[str, int]:
    """The rows dbt's adapter says the model wrote, for adapters that say it."""
    response = node.get("adapter_response")
    rows = response.get("rows_affected") if isinstance(response, Mapping) else None
    try:
        count = int(str(rows))
    except ValueError:
        return {}
    return {"rows_out": count} if count >= 0 else {}


def _test_message(check: CheckResult) -> str:
    """dbt's message for a failed test, or how many rows failed it."""
    for item in check.metadata.get("sample") or []:
        if isinstance(item, Mapping) and item.get("message"):
            return _ANSI.sub("", str(item["message"])).strip()
    return f"{check.metadata.get('failed_count')} rows"


def _failure_text(
    node: Mapping[str, Any], checks: list[CheckResult], missing_tests: list[str]
) -> str | None:
    """What went wrong with one model, in dbt's own words."""
    if node and node.get("status") != "success":
        # dbt starts with a line that only names the node; a summary of the run shows one line.
        said = _ANSI.sub("", str(node.get("message") or "")).strip()
        return re.sub(r"^(\w+ Error in .*)\n\s*", r"\1: ", said) or None
    reasons = [
        f"{check.check_name} failed ({_test_message(check)})"
        for check in checks
        if check.metadata.get("status") in {"fail", "error", "runtime error"}
    ]
    if node and missing_tests:
        names = ", ".join(test_id.split(".")[2] for test_id in missing_tests)
        reasons.append(f"dbt reported no result for its tests: {names}")
    rows = "".join(
        rows_text(
            check.check_name,
            failed_rows(check.metadata.get("query_or_sql"), resolve_project_root(None)),
            check.metadata.get("failed_count"),
        )
        for check in checks
        if check.metadata.get("status") == "fail"
    )
    return "; ".join(reasons) + rows or None


@dataclass(frozen=True, slots=True)
class _CheckContract:
    """Minimal check metadata contract used for dbt test outputs.

    Internal dataclass for normalizing dbt test result data before converting to
    phlo CheckResult objects. Provides a consistent interface for test metadata
    including failure counts, SQL queries, and sample data. ``source`` identifies
    the origin (always "dbt" for dbt tests); ``failed_count`` counts rows that
    failed the test; ``partition_key`` optionally identifies the test run's
    partition alongside the optional ``total_count``; ``query_or_sql`` carries the
    compiled SQL used for the test; ``repro_sql`` is reproducible SQL for
    debugging (with LIMIT); ``sample`` holds sample failed rows for diagnostics.

    Example:
        >>> contract = _CheckContract(
        ...     source="dbt",
        ...     failed_count=5,
        ...     partition_key="2024-01-01",
        ...     query_or_sql="SELECT * FROM table WHERE condition"
        ... )
        >>> metadata = contract.to_metadata()
    """

    source: str
    failed_count: int
    partition_key: str | None = None
    total_count: int | None = None
    query_or_sql: str | None = None
    repro_sql: str | None = None
    sample: list[Any] | None = None

    def to_metadata(self) -> dict[str, Any]:
        """Export contract fields as metadata dict.

        Converts the check contract into a metadata dictionary suitable for inclusion
        in phlo CheckResult objects. Only includes non-None values to keep metadata
        clean.
        """
        metadata: dict[str, Any] = {
            "source": self.source,
            "failed_count": self.failed_count,
        }
        if self.partition_key is not None:
            metadata["partition_key"] = self.partition_key
        if self.total_count is not None:
            metadata["total_count"] = self.total_count
        if self.query_or_sql is not None:
            metadata["query_or_sql"] = self.query_or_sql
        if self.repro_sql is not None:
            metadata["repro_sql"] = self.repro_sql
        if self.sample is not None:
            metadata["sample"] = self.sample[:20]
        return metadata


def _sanitize_name(value: str) -> str:
    """Normalize a string into a Dagster-safe identifier segment."""
    cleaned = "".join(char if char.isalnum() else "_" for char in value.strip())
    cleaned = "_".join(part for part in cleaned.split("_") if part)
    return cleaned or "unknown"


def _dbt_check_name(test_type: str, target: str, identity: str) -> str:
    """Build a stable, target-scoped Dagster check name for a dbt test."""
    return "__".join(
        ("dbt", _sanitize_name(test_type), _sanitize_name(target), _sanitize_name(identity))
    )


def _severity_for_dbt_test(
    *, test_type: str | None, tags: Iterable[str] | None, configured: str | None = None
) -> str:
    """Map dbt test metadata to a phlo severity label.

    Explicit tags take precedence: ``blocking`` forces ``error`` and
    ``warn``/``anomaly`` forces ``warn``. Then ``severity: warn`` in the test's
    own config makes it warn. Otherwise structural integrity tests (not_null,
    unique, relationships) are ``error`` and every other test type warns.
    """
    warn_tags = {"warn", "anomaly"}
    blocking_tags = {"blocking"}
    blocking_test_types = {"not_null", "unique", "relationships"}
    normalized_tags = {tag.strip().lower() for tag in (tags or []) if tag and tag.strip()}
    normalized_test_type = (test_type or "").strip().lower()
    if normalized_tags & blocking_tags:
        return "error"
    if normalized_tags & warn_tags or (configured or "").strip().lower() == "warn":
        return "warn"
    if normalized_test_type in blocking_test_types:
        return "error"
    return "warn"


def extract_dbt_asset_checks(
    run_results: Mapping[str, Any],
    manifest: Mapping[str, Any],
    *,
    translator: DbtSpecTranslator,
    partition_key: str | None,
    max_sql_chars: int = 100_000,
) -> list[CheckResult]:
    """Convert dbt run results into phlo check results.

    Extracts test results from dbt run_results.json and manifest.json files,
    converting them into phlo CheckResult objects. Handles various test types,
    severity mapping, and SQL extraction for quality reporting. ``run_results``
    and ``manifest`` are the parsed dbt payloads, ``translator`` resolves target
    asset keys from dbt nodes, ``partition_key`` optionally tags emitted checks
    (e.g., "2024-01-01"), and ``max_sql_chars`` bounds the SQL length included in
    metadata (default 100,000). Exceptions during asset key translation may occur
    but are logged, not propagated. Returns CheckResult objects derived from dbt
    test nodes.

    Example:
        >>> import json
        >>> from pathlib import Path
        >>> from phlo_dbt.translator import DbtSpecTranslator
        >>>
        >>> run_results = json.loads(Path("target/run_results.json").read_text())
        >>> manifest = json.loads(Path("target/manifest.json").read_text())
        >>>
        >>> checks = extract_dbt_asset_checks(
        ...     run_results=run_results,
        ...     manifest=manifest,
        ...     translator=DbtSpecTranslator(),
        ...     partition_key="2024-01-01"
        ... )
        >>>
        >>> passed = sum(1 for c in checks if c.passed)
        >>> failed = len(checks) - passed
        >>> print(f"Tests: {passed} passed, {failed} failed")
    """
    checks: list[CheckResult] = []
    result_entries = run_results.get("results", []) or []
    logger.info(
        "dbt_asset_checks_extraction_started",
        result_count=len(result_entries) if isinstance(result_entries, list) else 0,
        partition_key=partition_key,
    )

    for result in result_entries:
        unique_id = result.get("unique_id")
        if not isinstance(unique_id, str) or not unique_id.startswith("test."):
            continue

        status = (result.get("status") or "").strip().lower()
        passed = status in {"pass", "skipped", "skip"}

        test_props = _manifest_nodes(manifest).get(unique_id, {})
        if not isinstance(test_props, Mapping):
            continue
        resolved = _resolve_dbt_test(
            manifest, unique_id, test_props, translator, dependency_fallback=result
        )
        if resolved is None:
            continue

        tags = _dbt_tags(test_props)
        failures = _int_or_none(result.get("failures"))
        failed_count = 0 if passed else (failures if failures is not None else 1)

        severity: str | None
        if passed:
            severity = None
        elif status == "fail":
            severity_label = _severity_for_dbt_test(test_type=resolved.test_type, tags=tags)
            severity = severity_label or "error"
        elif status == "warn":
            # dbt says a warning is all this is, unless a tag says that it blocks.
            severity = _severity_for_dbt_test(
                test_type=resolved.test_type, tags=tags, configured="warn"
            )
        else:
            severity = "error"

        compiled_sql = _dbt_compiled_sql(test_props)
        compiled_sql = _truncate(compiled_sql, max_chars=max_sql_chars)

        contract = _CheckContract(
            source="dbt",
            partition_key=partition_key,
            failed_count=failed_count,
            total_count=None,
            query_or_sql=compiled_sql,
            repro_sql=_repro_sql_from_sql(compiled_sql),
            sample=_sample_for_result(result, passed=passed),
        )

        metadata: dict[str, Any] = {
            **contract.to_metadata(),
            "status": status or "unknown",
            "test_unique_id": unique_id,
            "test_type": resolved.test_type,
            "target_unique_id": resolved.target_unique_id,
            "target_name": resolved.target_name,
        }
        if tags:
            metadata["tags"] = sorted(tags)
        if failures is not None:
            metadata["failed_rows"] = failures

        checks.append(
            CheckResult(
                asset_key=resolved.asset_key,
                check_name=resolved.check_name,
                passed=passed,
                severity=severity,
                metadata=metadata,
            )
        )

    logger.info(
        "dbt_asset_checks_extraction_finished",
        check_count=len(checks),
        partition_key=partition_key,
    )
    return checks


def dbt_asset_check_specs(
    manifest: Mapping[str, Any], *, translator: DbtSpecTranslator
) -> list[AssetCheckSpec]:
    """Build Dagster-declarable check specs for dbt tests in a manifest.

    The dbt asset runner emits the corresponding ``CheckResult`` values after each
    build. Declaring these specs during discovery lets orchestrators accept those
    runtime results as native asset-check events. ``manifest`` is the parsed dbt
    manifest payload and ``translator`` resolves target asset keys from dbt nodes.
    Returns check specifications for dbt tests with resolvable target assets.
    """
    specs, _ = dbt_asset_check_index(manifest, translator=translator)
    return specs


def dbt_asset_check_index(
    manifest: Mapping[str, Any], *, translator: DbtSpecTranslator
) -> tuple[list[AssetCheckSpec], dict[str, tuple[str, ...]]]:
    """Resolve manifest tests once for discovery specs and owned build selectors.

    Specs deduplicate asset/check identities in manifest order. Selectable names
    retain duplicates and their original spelling and order, independently of
    spec deduplication. The index belongs to this discovery, never a global cache.
    """
    nodes = _manifest_nodes(manifest)

    specs: list[AssetCheckSpec] = []
    names: dict[str, list[str]] = {}
    seen: set[tuple[str, str]] = set()
    for unique_id, test_props in nodes.items():
        if not isinstance(unique_id, str) or not unique_id.startswith("test."):
            continue
        if not isinstance(test_props, Mapping):
            continue

        resolved = _resolve_dbt_test(manifest, unique_id, test_props, translator)
        if resolved is None or resolved.of_source:
            # Tests of sources run by themselves: see phlo_dbt.source_tests.
            continue
        name = test_props.get("name")
        if isinstance(name, str) and name:
            names.setdefault(resolved.asset_key, []).append(name)
        identity = (resolved.asset_key, resolved.check_name)
        if identity in seen:
            logger.warning(
                "dbt_asset_check_spec_duplicate",
                test_unique_id=unique_id,
                asset_key=resolved.asset_key,
                check_name=resolved.check_name,
            )
            continue
        seen.add(identity)
        specs.append(_check_spec(resolved, test_props))

    for asset_key, unit_tests in _unit_tests_by_asset(manifest, translator).items():
        # dbt build leaves a model's unit tests out under --indirect-selection
        # empty, so select them by name; they run before their model and a
        # failure skips it, as a failing data test would.
        names.setdefault(asset_key, []).extend(
            f"unit_test:{props['name']}" for _, props in unit_tests
        )
    return specs, {key: tuple(values) for key, values in names.items()}


def _check_spec(test: _ResolvedDbtTest, props: Mapping[str, Any]) -> AssetCheckSpec:
    severity = _severity_for_dbt_test(
        test_type=test.test_type, tags=_dbt_tags(props), configured=_configured_severity(props)
    )
    return AssetCheckSpec(
        name=test.check_name,
        asset_key=test.asset_key,
        blocking=severity == "error",
        severity=severity,
    )


def dbt_source_checks(
    manifest: Mapping[str, Any], *, translator: DbtSpecTranslator
) -> dict[str, tuple[str, AssetCheckSpec]]:
    """Map each test that reads only sources to the source it tests and its check."""
    found: dict[str, tuple[str, AssetCheckSpec]] = {}
    for unique_id, props in _manifest_nodes(manifest).items():
        if not unique_id.startswith("test.") or not isinstance(props, Mapping):
            continue
        test = _resolve_dbt_test(manifest, unique_id, props, translator)
        if test is not None and test.of_source:
            found[unique_id] = (test.target_unique_id, _check_spec(test, props))
    return found


_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _unit_tests_by_asset(
    manifest: Mapping[str, Any], translator: DbtSpecTranslator
) -> dict[str, list[tuple[str, Mapping[str, Any]]]]:
    """Map each model's asset key to its dbt unit tests (``unit_tests:`` in YAML)."""
    unit_tests = manifest.get("unit_tests") or {}
    nodes = _manifest_nodes(manifest)
    owned: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
    if not isinstance(unit_tests, Mapping):
        return owned
    for unique_id, props in unit_tests.items():
        if not isinstance(props, Mapping) or not isinstance(props.get("name"), str):
            continue
        depends_on = props.get("depends_on")
        parents = depends_on.get("nodes") if isinstance(depends_on, Mapping) else None
        model = next(
            (
                nodes[parent]
                for parent in parents or ()
                if isinstance(nodes.get(parent), Mapping)
                and nodes[parent].get("resource_type") == "model"
                and nodes[parent].get("name") == props.get("model")
            ),
            None,
        )
        if model is None:
            continue
        try:
            asset_key = translator.get_asset_key(model)
        except Exception:
            # Discovery omits nodes whose asset keys cannot be translated.
            continue
        owned.setdefault(asset_key, []).append((str(unique_id), props))
    return owned


def seeds_read_by_tests(
    manifest: Mapping[str, Any], *, translator: DbtSpecTranslator
) -> dict[str, list[str]]:
    """Map each asset to the other seeds that its tests read, such as a relationship's ``to``.

    The tests of an asset run right after it, so those seeds have to be loaded
    before it. dbt sees to that inside one build, but seeds are built apart from
    models.
    """
    nodes = _manifest_nodes(manifest)
    found: dict[str, list[str]] = {}
    for unique_id, props in nodes.items():
        if not unique_id.startswith("test.") or not isinstance(props, Mapping):
            continue
        parents = [nodes.get(parent) for parent in _parents(props)]
        seeds = [
            translator.get_asset_key(parent)
            for parent in parents
            if isinstance(parent, Mapping) and parent.get("resource_type") == "seed"
        ]
        test = _resolve_dbt_test(manifest, unique_id, props, translator) if seeds else None
        if (
            test is not None
            and not test.of_source
            and nodes[test.target_unique_id].get("resource_type") != "seed"
        ):
            known = found.setdefault(test.asset_key, [])
            known.extend(seed for seed in seeds if seed not in known)
    return found


def dbt_asset_check_names(
    manifest: Mapping[str, Any], *, asset_key: str, translator: DbtSpecTranslator
) -> list[str]:
    """Return dbt-selectable test names owned by a dbt asset.

    Ownership uses the same ``attached_node``-first resolution as declared
    asset checks, so relationship tests belong to their attached model rather
    than every model listed in ``depends_on.nodes``.
    """
    test_names: list[str] = []
    for unique_id, test_props in _manifest_nodes(manifest).items():
        if not isinstance(unique_id, str) or not unique_id.startswith("test."):
            continue
        if not isinstance(test_props, Mapping):
            continue
        resolved = _resolve_dbt_test(manifest, unique_id, test_props, translator)
        name = test_props.get("name")
        if (
            resolved is not None
            and not resolved.of_source
            and resolved.asset_key == asset_key
            and isinstance(name, str)
            and name
        ):
            test_names.append(name)
    test_names.extend(
        f"unit_test:{props['name']}"
        for _, props in _unit_tests_by_asset(manifest, translator).get(asset_key, [])
    )
    return test_names


@dataclass(frozen=True, slots=True)
class _ResolvedDbtTest:
    """Shared target and identity contract for a manifest dbt test."""

    asset_key: str
    check_name: str
    target_name: str
    target_unique_id: str
    test_type: str

    @property
    def of_source(self) -> bool:
        """Whether the test reads only tables that dbt does not build."""
        return self.target_unique_id.startswith("source.")


def _manifest_nodes(manifest: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return the manifest node mapping when it has the expected shape."""
    nodes = manifest.get("nodes") or {}
    return nodes if isinstance(nodes, Mapping) else {}


def _resolve_dbt_test(
    manifest: Mapping[str, Any],
    test_unique_id: str,
    test_props: Mapping[str, Any],
    translator: DbtSpecTranslator,
    *,
    dependency_fallback: Mapping[str, Any] | None = None,
) -> _ResolvedDbtTest | None:
    """Resolve one dbt test's owning asset and stable Dagster identity.

    dbt's ``attached_node`` identifies the model under test for relationship
    checks, where ``depends_on.nodes`` also contains the referenced model.
    Older manifests without ``attached_node`` retain the dependency fallback.
    Runtime extraction can additionally use the result's dependencies when an
    older manifest omits them from its test node.
    """
    nodes = _manifest_nodes(manifest)
    attached_node = test_props.get("attached_node")
    target_unique_id = attached_node if isinstance(attached_node, str) else None
    if target_unique_id not in nodes:
        depends_on = test_props.get("depends_on") or {}
        if (
            not isinstance(depends_on, Mapping)
            and dependency_fallback is not None
            or not depends_on
            and dependency_fallback is not None
        ):
            depends_on = dependency_fallback.get("depends_on") or {}
        depends_nodes = depends_on.get("nodes") if isinstance(depends_on, Mapping) else []
        target_unique_id = (
            _tested_node(list(depends_nodes), nodes)
            if isinstance(depends_nodes, Iterable)
            else None
        )
        if target_unique_id and target_unique_id.startswith("source."):
            target_unique_id = _tested_source(test_props, manifest) or target_unique_id
    if target_unique_id is None:
        return None
    target_props = nodes.get(target_unique_id) or (manifest.get("sources") or {}).get(
        target_unique_id
    )
    if not isinstance(target_props, Mapping):
        return None
    try:
        asset_key = translator.get_asset_key(target_props)
    except Exception:
        logger.exception(
            "dbt_asset_check_target_translate_failed",
            test_unique_id=test_unique_id,
            target_unique_id=target_unique_id,
        )
        return None

    test_type = _dbt_test_type(test_props, fallback_unique_id=test_unique_id)
    target_name = str(
        target_props.get("name") or target_props.get("alias") or target_unique_id.split(".")[-1]
    )
    node_name = test_props.get("name")
    identity = (
        node_name.strip() if isinstance(node_name, str) and node_name.strip() else test_unique_id
    )
    return _ResolvedDbtTest(
        asset_key=asset_key,
        check_name=_dbt_check_name(test_type, target_name, identity),
        target_name=target_name,
        target_unique_id=target_unique_id,
        test_type=test_type,
    )


def _tested_node(values: list[object], nodes: Mapping[str, Any]) -> str | None:
    """Return which of the nodes a test reads it belongs to: a model if there is one.

    A source comes before a seed, which hardly ever changes.
    """
    if model := _last_built_model(values, nodes):
        return model
    names = [value for value in values if isinstance(value, str)]
    for kind in ("snapshot.", "source."):
        if found := next((name for name in names if name.startswith(kind)), None):
            return found
    return next(iter(names), None)


def _tested_source(test_props: Mapping[str, Any], manifest: Mapping[str, Any]) -> str | None:
    """Return the source a test is declared on, when it also reads another one.

    dbt keeps that only as the ``source(...)`` call it hands to the test.
    """
    arguments = (test_props.get("test_metadata") or {}).get("kwargs") or {}
    call = re.search(
        r"""source\(\s*['"](.+?)['"]\s*,\s*['"](.+?)['"]""", str(arguments.get("model") or "")
    )
    for unique_id in _parents(test_props) if call else ():
        source = (manifest.get("sources") or {}).get(unique_id) or {}
        if call and (source.get("source_name"), source.get("name")) == call.groups():
            return unique_id
    return None


def _last_built_model(values: Iterable[object], nodes: Mapping[str, Any]) -> str | None:
    """Return the first model in ``values`` that no other model in it is built from.

    A test that compares a model with one further on can only run after both.
    """
    models = [item for item in values if isinstance(item, str) and item.startswith("model.")]
    if len(models) < 2:
        return next(iter(models), None)
    read: set[str] = set()
    following = [parent for model in models for parent in _parents(nodes.get(model))]
    while following:
        if (parent := following.pop()) not in read:
            read.add(parent)
            following.extend(_parents(nodes.get(parent)))
    return next((model for model in models if model not in read), models[0])


def _parents(props: object) -> list[str]:
    depends_on = props.get("depends_on") if isinstance(props, Mapping) else None
    parents = depends_on.get("nodes") if isinstance(depends_on, Mapping) else None
    return [parent for parent in parents or () if isinstance(parent, str)]


def _dbt_test_type(test_props: Mapping[str, Any], *, fallback_unique_id: str) -> str:
    """Infer the dbt test type label from node properties.

    Returns the normalized test type string from ``test_props``, falling back to
    ``fallback_unique_id`` when no explicit type is present.
    """
    test_metadata = test_props.get("test_metadata")
    if isinstance(test_metadata, Mapping):
        name = test_metadata.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    resource_type = test_props.get("resource_type")
    if isinstance(resource_type, str) and resource_type.strip():
        return resource_type.strip()
    return fallback_unique_id.split(".")[-1]


def _dbt_tags(test_props: Mapping[str, Any]) -> set[str]:
    """Extract unique, trimmed, non-empty dbt tags from ``test_props``."""
    tags = test_props.get("tags")
    if not isinstance(tags, list):
        return set()
    normalized: set[str] = set()
    for tag in tags:
        if isinstance(tag, str) and tag.strip():
            normalized.add(tag.strip())
    return normalized


def _configured_severity(test_props: Mapping[str, Any]) -> str | None:
    """Return the ``severity`` in the test's dbt config, if it has one."""
    config = test_props.get("config")
    severity = config.get("severity") if isinstance(config, Mapping) else None
    return severity if isinstance(severity, str) else None


def _dbt_compiled_sql(test_props: Mapping[str, Any]) -> str | None:
    """Return compiled SQL text from known dbt node keys in ``test_props``, or
    ``None`` when unavailable.
    """
    for key in ("compiled_code", "compiled_sql", "raw_code"):
        value = test_props.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _sample_for_result(result: Mapping[str, Any], *, passed: bool) -> list[dict[str, Any]]:
    """Build sample metadata rows for quality diagnostics from a dbt ``result`` entry."""
    if passed:
        return []
    sample: dict[str, Any] = {}
    message = result.get("message")
    if isinstance(message, str) and message.strip():
        sample["message"] = message
    failures = _int_or_none(result.get("failures"))
    if failures is not None:
        sample["failed_rows"] = failures
    return [sample] if sample else []


def _truncate(value: str | None, *, max_chars: int) -> str | None:
    """Trim long strings to a bounded size.

    Returns ``value`` unchanged when short enough, truncated to fit ``max_chars``
    otherwise.
    """
    if value is None:
        return None
    if len(value) <= max_chars:
        return value
    return value[: max_chars - 20] + "\n-- [truncated]"


def _repro_sql_from_sql(sql: str | None) -> str | None:
    """Create a reproducible SQL snippet for debugging failed checks.

    Appends a row limit to ``sql`` when missing; returns ``None`` when no SQL.
    """
    if sql is None:
        return None
    trimmed = sql.strip()
    if not trimmed:
        return None
    lower = trimmed.lower()
    if "limit" in lower:
        return trimmed
    return f"{trimmed}\nLIMIT 500"


def _int_or_none(value: object) -> int | None:
    """Safely coerce ``value`` to ``int``, returning ``None`` when coercion fails."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value))
    except (ValueError, TypeError):
        return None
