"""Pandera contract checks for DLT ingestion assets.

This module provides Pandera schema validation integration for DLT-based
ingestion pipelines. It handles the evaluation of data contracts against
staged Parquet files and converts validation results into Phlo-compatible
check results.

Key Components:
    - :class:`PanderaContractEvaluation`: Result container for validation outcomes
    - :class:`PanderaContractValidationError`: Exception for validation failures
    - :func:`evaluate_pandera_contract`: Validate DataFrame against schema
    - :func:`evaluate_pandera_contract_parquet`: Validate single Parquet file
    - :func:`evaluate_pandera_contract_parquet_files`: Validate multiple Parquet files
    - :func:`reject_failing_rows`: Take the failing rows out of the staged files
    - :func:`pandera_contract_asset_check_result`: Convert to Phlo check result

Validation Flow:
    1. DLT extracts data to Parquet files
    2. Parquet files are validated against Pandera schema
    3. Results are converted to Phlo check results
    4. In strict mode, failures abort before data is visible

See Also:
    - :mod:`phlo_dlt.decorator`: Decorator that orchestrates validation
    - :mod:`phlo_dlt.executor`: Executor that triggers validation
    - Pandera documentation: https://pandera.readthedocs.io/

"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pandas as pd
from phlo.capabilities.specs import CheckResult
from phlo.exceptions import NonRetryableError
from phlo.ingest_policies.rejected_rows import RejectedRows
from phlo.operations.parquet_validation import (
    ValidationMode,
    align_datetime_series,
    contract_frames,
    evaluate_parquet_contract,
    with_exact_decimals,
)

if TYPE_CHECKING:
    import pyarrow as pa

PANDERA_CONTRACT_CHECK_NAME = "pandera_contract"
_ISO_TIMESTAMP_LIKE = re.compile(r"\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2})?")
_PANDERA_INSTALL_HINT = (
    "pandera is required for validation; install the quality provider "
    "(for example, pip install phlo-pandera or pip install pandera)"
)

# Pandera contract results are evidence for the Pandera quality provider's run
# evidence contribution, whichever ingestion provider ran them.
EVIDENCE_PROVIDER = "pandera"


def _dlt_normalization_hint(failure_cases: pd.DataFrame, schema: Any) -> str | None:
    """Detect string-typed contract fields defeated by DLT's ISO-8601 staging.

    DLT normalizes ISO-8601 strings to timestamps while staging to parquet, so
    a contract field typed ``Series[str]`` fails pattern checks against
    timestamp values. When that signature appears, return an actionable hint.
    """
    try:
        hinted: set[str] = set()
        for case in failure_cases.to_dict("records"):
            column = case.get("column")
            column_config = schema.columns.get(column) if column is not None else None
            if column_config is None or "str" not in str(column_config.dtype).lower():
                continue
            failure_value = str(case.get("failure_case", ""))
            if _ISO_TIMESTAMP_LIKE.search(failure_value):
                hinted.add(str(column))
        if hinted:
            return (
                "Hint: DLT normalizes ISO-8601 source values to timestamps during "
                f"staging; type {sorted(hinted)} as Series[datetime] (or coerce the "
                "source before returning it)."
            )
    except Exception:  # noqa: BLE001 - hints are best-effort only
        return None
    return None


_DLT_VARIANT = re.compile(r"__v_[a-z]+$")
_MAX_FAILED_RULES = 5
# Pandera's names for its own checks, in words.
_RULE_WORDS = {
    "not_nullable": "has empty values",
    "field_uniqueness": "has repeated values",
}


def _failed_rules(evaluation: PanderaContractEvaluation) -> list[str]:
    """Name each column and the rule it broke, without the failing values.

    Read from the kept failure cases, so counts are given only when every
    failure was kept.
    """
    counts: dict[str, int] = {}
    for case in evaluation.sample:
        if "check" not in case:
            continue
        check = str(case["check"])
        if check == "column_in_dataframe":
            # The "failing value" of this check is the missing column's name.
            rule = f"column {case.get('failure_case')} is missing"
        else:
            column = case.get("column")
            words = _RULE_WORDS.get(check, f"fails {check}")
            rule = f"{column} {words}" if column else words
        counts[rule] = counts.get(rule, 0) + 1
    counted = evaluation.failed_count <= len(evaluation.sample)
    named = [f"{rule} ({count:,})" if counted else rule for rule, count in counts.items()]
    hidden = len(named) - _MAX_FAILED_RULES
    return [*named[:_MAX_FAILED_RULES], *([f"and {hidden} more"] if hidden > 0 else [])]


def _pandera_schema_errors() -> type[Exception]:
    """Return Pandera's lazy validation exception class."""
    try:
        import pandera.errors
    except ModuleNotFoundError as exc:
        raise ImportError(_PANDERA_INSTALL_HINT) from exc

    return pandera.errors.SchemaErrors


def _pandas_datetime_engine() -> type[Any]:
    """Return Pandera's pandas datetime dtype marker."""
    try:
        from pandera.engines import pandas_engine
    except ModuleNotFoundError as exc:
        raise ImportError(_PANDERA_INSTALL_HINT) from exc

    return pandas_engine.DateTime


@dataclass(frozen=True, slots=True)
class PanderaContractEvaluation:
    """Result summary for Pandera schema contract evaluation.

    Captures pass/fail status, failed and total record counts, up to 20
    sample failure cases, and the error message when validation raised.

    Example:
        ```python
        evaluation = PanderaContractEvaluation(
            passed=True,
            failed_count=0,
            total_count=1000,
            sample=[],
            error=None,
        )
        ```

    """

    passed: bool
    failed_count: int
    total_count: int
    sample: list[dict[str, Any]]
    error: str | None = None
    failed_rows: int | None = None
    """Rows with at least one failure, or None when a failure is not about one row."""


# Not frozen: Python itself sets the traceback and notes of a raised exception,
# and a frozen one answers with a TypeError that hides the validation failure.
@dataclass(slots=True, eq=False)
class PanderaContractValidationError(NonRetryableError, RuntimeError):
    """Raised when strict Pandera validation fails before a visible write.

    Raised when strict validation is enabled and the contract check fails;
    carries the evaluation details and the Parquet paths that were validated.

    Example:
        ```python
        try:
            evaluation = evaluate_pandera_contract_parquet(path, schema_class=MySchema)
            if not evaluation.passed:
                raise PanderaContractValidationError(
                    evaluation=evaluation,
                    parquet_paths=(path,)
                )
        except PanderaContractValidationError as e:
            print(f"Validation failed: {e.evaluation.error}")
        ```

    """

    evaluation: PanderaContractEvaluation
    parquet_paths: tuple[Path, ...]
    check_results: tuple[CheckResult, ...] = ()

    def __post_init__(self) -> None:
        """Initialize the RuntimeError base class with a message that counts the failures.

        Only columns, rules and counts are included: the failing values stay
        in ``evaluation``.
        """
        message = "Pandera contract validation failed"
        failed, total = self.evaluation.failed_rows, self.evaluation.total_count
        if failed and total > 0:
            message += f": {failed:,} of {total:,} rows failed"
        rules = _failed_rules(self.evaluation)
        if rules:
            message += f": {'; '.join(rules)}"
        RuntimeError.__init__(self, message)


def _nullable_series_for_schema_column(column: Any, size: int) -> pd.Series:
    """Create a null-filled Series using the closest pandas dtype for a schema column."""
    column_dtype = getattr(column, "dtype", None)
    if isinstance(column_dtype, _pandas_datetime_engine()):
        return pd.Series([pd.NaT] * size, dtype="datetime64[ns]")

    dtype_name = str(column_dtype).lower()
    nullable_dtype_map = {
        "string": "string[pyarrow]",
        "string[pyarrow]": "string[pyarrow]",
        "int64": "Int64",
        "int32": "Int32",
        "int16": "Int16",
        "int8": "Int8",
        "uint64": "UInt64",
        "uint32": "UInt32",
        "uint16": "UInt16",
        "uint8": "UInt8",
        "float64": "Float64",
        "float32": "Float32",
        "bool": "boolean",
        "boolean": "boolean",
    }
    dtype = nullable_dtype_map.get(dtype_name)
    if dtype is None:
        return pd.Series([None] * size, dtype="object")
    return pd.Series([None] * size, dtype=dtype)


def _evaluate_parquet(
    paths: Path | list[Path],
    *,
    schema_class: type[Any],
    mode: ValidationMode,
    batch_size: int,
    sample_size: int,
) -> PanderaContractEvaluation:
    """Validate Parquet frame by frame, adding up the failing rows of each frame."""
    failed_rows: list[int | None] = []

    def evaluate(frame: pd.DataFrame) -> PanderaContractEvaluation:
        evaluation = evaluate_pandera_contract(frame, schema_class=schema_class)
        failed_rows.append(evaluation.failed_rows)
        return evaluation

    summary = evaluate_parquet_contract(
        paths,
        schema_class=schema_class,
        evaluate=evaluate,
        mode=mode,
        batch_size=batch_size,
        sample_size=sample_size,
    )
    known = [rows for rows in failed_rows if rows is not None]
    return PanderaContractEvaluation(
        *summary, failed_rows=sum(known) if len(known) == len(failed_rows) else None
    )


def evaluate_pandera_contract_parquet(
    parquet_path: Path,
    *,
    schema_class: type[Any],
    mode: ValidationMode = "materialized",
    batch_size: int = 65_536,
    sample_size: int = 1_000,
) -> PanderaContractEvaluation:
    """Load parquet data and validate it against a Pandera schema class.

    Reads the Parquet file into a DataFrame and validates it against
    ``schema_class`` (a Pandera DataFrameModel subclass).

    Example:
        ```python
        from pathlib import Path
        from phlo_dlt.pandera_checks import evaluate_pandera_contract_parquet

        result = evaluate_pandera_contract_parquet(
            Path("/tmp/data.parquet"),
            schema_class=UserSchema,
        )
        print(f"Passed: {result.passed}, Failed: {result.failed_count}")
        ```

    See Also:
        :func:`evaluate_pandera_contract`: Core validation logic.
        :func:`evaluate_pandera_contract_parquet_files`: For multiple files.

    """
    return _evaluate_parquet(
        parquet_path,
        schema_class=schema_class,
        mode=mode,
        batch_size=batch_size,
        sample_size=sample_size,
    )


def evaluate_pandera_contract_parquet_files(
    parquet_paths: list[Path],
    *,
    schema_class: type[Any],
    mode: ValidationMode = "materialized",
    batch_size: int = 65_536,
    sample_size: int = 1_000,
) -> PanderaContractEvaluation:
    """Load one or more parquet files and validate them as a single staged dataset.

    Concatenates the files into a single DataFrame before validating, for
    ingestion runs that produce multiple Parquet files. Raises
    FileNotFoundError when ``parquet_paths`` is empty.

    Example:
        ```python
        from pathlib import Path
        from phlo_dlt.pandera_checks import evaluate_pandera_contract_parquet_files

        paths = [Path("/tmp/part1.parquet"), Path("/tmp/part2.parquet")]
        result = evaluate_pandera_contract_parquet_files(
            paths,
            schema_class=UserSchema,
        )
        ```

    See Also:
        :func:`evaluate_pandera_contract_parquet`: For single file validation.

    """
    return _evaluate_parquet(
        parquet_paths,
        schema_class=schema_class,
        mode=mode,
        batch_size=batch_size,
        sample_size=sample_size,
    )


_NULLABLE_DTYPES = {
    "int64": "Int64",
    "int32": "Int32",
    "int16": "Int16",
    "int8": "Int8",
    "uint64": "UInt64",
    "uint32": "UInt32",
    "uint16": "UInt16",
    "uint8": "UInt8",
    "bool": "boolean",
}


def _holding_empty_values(df: pd.DataFrame, schema: Any) -> tuple[pd.DataFrame, Any]:
    """Return the frame and contract with nullable whole-number and boolean columns readable.

    Pandas turns an integer or boolean column that has an empty value into another
    type, so the contract refused what it allows. Those columns are checked in the
    pandas type that holds empty values.
    """
    dtypes: dict[str, str] = {}
    for name, column in schema.columns.items():
        if not column.nullable or name not in df.columns or not df[name].isna().any():
            continue
        declared = str(column.dtype)
        dtype = _NULLABLE_DTYPES.get(declared)
        if dtype is None and declared not in _NULLABLE_DTYPES.values():
            continue
        dtypes[name] = dtype or declared
    converted: dict[str, pd.Series] = {}
    for name, dtype in dtypes.items():
        # A fraction or a text stays as it is, and fails the contract.
        with contextlib.suppress(TypeError, ValueError):
            converted[name] = df[name].astype(cast(Any, dtype))
    if not converted:
        return df, schema
    return df.assign(**converted), schema.update_columns(
        {name: {"dtype": dtypes[name]} for name in converted}
    )


def _as_stored(df: pd.DataFrame, schema: Any) -> tuple[pd.DataFrame, Any]:
    """The frame and contract as the check reads them; never changes ``df``."""
    return _holding_empty_values(*with_exact_decimals(_frame_for_contract(df, schema), schema))


def _frame_for_contract(df: pd.DataFrame, schema: Any) -> pd.DataFrame:
    """``df`` with missing nullable columns added and datetime text parsed; never changes ``df``."""
    missing_nullable = [
        name for name, col in schema.columns.items() if col.nullable and name not in df.columns
    ]
    if missing_nullable:
        validated_df = df.copy()
        for column_name in missing_nullable:
            validated_df[column_name] = _nullable_series_for_schema_column(
                schema.columns[column_name],
                size=len(validated_df),
            )
    else:
        validated_df = df
    # Best-effort datetime coercion: only string/object columns are parsed and
    # a failed parse is left untouched so Pandera reports it as a failure case.

    datetime_columns = [
        name
        for name, column in schema.columns.items()
        if isinstance(column.dtype, _pandas_datetime_engine())
    ]
    for column_name in datetime_columns:
        if column_name not in validated_df.columns:
            continue
        series = validated_df[column_name]
        if pd.api.types.is_datetime64_any_dtype(series):
            aligned = align_datetime_series(series, schema.columns[column_name].dtype)
            if aligned is not series:
                if validated_df is df:
                    validated_df = df.copy()
                validated_df[column_name] = aligned
            continue
        if not (pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series)):
            continue
        try:
            if validated_df is df:
                validated_df = df.copy()
            validated_df[column_name] = align_datetime_series(
                pd.to_datetime(series), schema.columns[column_name].dtype
            )
        except (ValueError, TypeError):
            pass

    return validated_df


def reject_failing_rows(
    parquet_paths: list[Path],
    *,
    schema_class: type[Any],
    mode: ValidationMode = "materialized",
    batch_size: int = 65_536,
) -> RejectedRows | None:
    """Take the rows that break a rule of their own out of the staged files.

    Returns them with the rules they broke, or None when there are none and the
    files are untouched. A failure that names no row, such as a missing column,
    is left for the contract check that follows.
    """
    broken: dict[int, list[tuple[str | None, str]]] = {}
    for frame in contract_frames(
        parquet_paths, schema_class=schema_class, mode=mode, batch_size=batch_size
    ):
        contract = schema_class.to_schema()
        validated, contract = _as_stored(frame, contract)
        try:
            contract.validate(validated, lazy=True)
        except _pandera_schema_errors() as err:
            for case in cast(Any, err).failure_cases.to_dict("records"):
                if pd.isna(case["index"]):
                    continue
                # A rule over the whole frame reports every column of the row.
                whole_row = case["schema_context"] == "DataFrameSchema"
                column = None if whole_row or pd.isna(case["column"]) else str(case["column"])
                rule = _RULE_WORDS.get(str(case["check"]), f"fails {case['check']}")
                broken.setdefault(int(case["index"]), []).append((column, rule))
        except Exception:  # noqa: BLE001,S112 # reason: the contract check that follows reports it
            continue
    if not broken:
        return None
    return _split_staged_rows(parquet_paths, broken)


def _split_staged_rows(
    parquet_paths: list[Path], broken: dict[int, list[tuple[str | None, str]]]
) -> RejectedRows:
    """Rewrite each staged file without its broken rows, numbered across the files."""
    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq

    total = 0
    rejected: list[pa.Table] = []
    kept_columns: set[str] = set()
    for path in parquet_paths:
        table = pq.read_table(str(path))
        keep = np.ones(table.num_rows, dtype=bool)
        keep[[row - total for row in broken if total <= row < total + table.num_rows]] = False
        total += table.num_rows
        good = table.filter(pa.array(keep))
        kept_columns.update(
            name for name in good.column_names if good[name].null_count < good.num_rows
        )
        if not keep.all():
            _name_wrong_types(table, broken, first_row=total - table.num_rows)
            rejected.append(table.filter(pa.array(~keep)))
            pq.write_table(good, str(path))
    rows = pa.concat_tables(rejected, promote_options="permissive")
    # dlt puts a value of the wrong type in a column of its own ("amount__v_text").
    # With the rows that had one gone, the table must not gain an empty column.
    unused = {
        name for name in rows.column_names if _DLT_VARIANT.search(name) and name not in kept_columns
    }
    for path in parquet_paths if unused else ():
        table = pq.read_table(str(path))
        pq.write_table(table.drop_columns(unused & set(table.column_names)), str(path))
    return RejectedRows(rows=rows, reasons=[broken[row] for row in sorted(broken)], total=total)


def _name_wrong_types(
    table: pa.Table, broken: dict[int, list[tuple[str | None, str]]], *, first_row: int
) -> None:
    """Say "has the wrong type", not "has empty values", where dlt moved the value aside."""
    variants: dict[str, list[str]] = {}
    for name in table.column_names:
        if match := _DLT_VARIANT.search(name):
            variants.setdefault(name[: match.start()], []).append(name)
    if not variants:
        return
    for row, rules in broken.items():
        if not first_row <= row < first_row + table.num_rows:
            continue
        broken[row] = [
            (column, "has the wrong type")
            if rule == _RULE_WORDS["not_nullable"]
            and any(
                table[name][row - first_row].is_valid for name in variants.get(column or "", ())
            )
            else (column, rule)
            for column, rule in rules
        ]


def evaluate_pandera_contract(
    df: pd.DataFrame,
    *,
    schema_class: type[Any],
) -> PanderaContractEvaluation:
    """Validate a dataframe against a Pandera schema class.

    Validates ``df`` against a Pandera DataFrameModel subclass. Before
    validating, null columns are added for missing nullable fields and
    string/object datetime columns are coerced; failures from either path
    surface in the evaluation result.

    Example:
        ```python
        import pandas as pd
        from phlo_dlt.pandera_checks import evaluate_pandera_contract

        df = pd.DataFrame({"id": [1, 2, 3], "name": ["a", "b", "c"]})
        result = evaluate_pandera_contract(df, schema_class=UserSchema)
        ```

    """
    schema = schema_class.to_schema()
    validated_df, schema = _as_stored(df, schema)
    try:
        schema.validate(validated_df, lazy=True)
    except _pandera_schema_errors() as err:
        failure_cases = cast(Any, err).failure_cases
        sample = failure_cases.head(20).to_dict(orient="records")
        error_text = str(err)
        hint = _dlt_normalization_hint(failure_cases, schema)
        if hint:
            error_text = f"{error_text} {hint}"
        return PanderaContractEvaluation(
            passed=False,
            failed_count=len(failure_cases),
            # One row can break several rules, and is still one row. A missing
            # column has no row index at all.
            failed_rows=None
            if failure_cases["index"].isna().any()
            else int(failure_cases["index"].nunique()),
            total_count=len(validated_df),
            sample=sample,
            error=error_text,
        )
    except Exception as exc:  # noqa: BLE001 - surface validation errors in check metadata
        return PanderaContractEvaluation(
            passed=False,
            failed_count=1,
            total_count=len(validated_df),
            sample=[{"error": str(exc)}],
            error=str(exc),
        )

    return PanderaContractEvaluation(
        passed=True,
        failed_count=0,
        total_count=len(df),
        sample=[],
        failed_rows=0,
    )


def pandera_contract_asset_check_result(
    evaluation: PanderaContractEvaluation,
    *,
    partition_key: str | None,
    asset_key: str,
    schema_class: type[Any],
    query_or_sql: str,
    blocking: bool = True,
    validation_mode: ValidationMode = "materialized",
) -> CheckResult:
    """Build a normalized Phlo check result from Pandera evaluation output.

    Converts an evaluation into a CheckResult for the orchestrator and UI,
    tagging it with the asset key, partition key, schema name, source
    query, counts, sample failures, and error severity on failure.

    Example:
        ```python
        from phlo_dlt.pandera_checks import (
            evaluate_pandera_contract_parquet,
            pandera_contract_asset_check_result,
        )

        evaluation = evaluate_pandera_contract_parquet(path, schema_class=MySchema)
        check_result = pandera_contract_asset_check_result(
            evaluation,
            partition_key="2024-01-01",
            asset_key="dlt_users",
            schema_class=MySchema,
            query_or_sql="parquet:///tmp/data.parquet",
        )
        ```

    """
    metadata: dict[str, Any] = {
        "source": EVIDENCE_PROVIDER,
        "blocking": blocking,
        "partition_key": partition_key,
        "failed_count": evaluation.failed_count,
        "total_count": evaluation.total_count,
        "query_or_sql": query_or_sql,
        "sample": evaluation.sample[:20],
        "schema": schema_class.__name__,
    }
    if validation_mode != "materialized":
        metadata["validation_mode"] = validation_mode
        metadata["validation_scope"] = "prefix_sample" if validation_mode == "sample" else "dataset"
    if evaluation.error:
        metadata["error"] = evaluation.error

    return CheckResult(
        passed=evaluation.passed,
        check_name=PANDERA_CONTRACT_CHECK_NAME,
        metadata=metadata,
        severity=None if evaluation.passed else ("error" if blocking else "warn"),
        asset_key=asset_key,
        evidence_provider=EVIDENCE_PROVIDER,
    )
