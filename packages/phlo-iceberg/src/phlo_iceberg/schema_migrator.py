"""Iceberg implementation of the SchemaMigrator protocol.

This module provides the ``IcebergSchemaMigrator`` class which implements
Phlo's schema migration capability for Iceberg tables. It supports detecting
schema changes, classifying their impact (safe/warning/breaking), and
applying migrations with approval workflows.

Supported change types:
    - ``add``: Add new columns (safe if nullable, breaking if required without default)
    - ``drop``: Remove columns (warning - data loss risk but recoverable via snapshots)
    - ``rename``: Rename columns (safe in Iceberg via native rename)
    - ``widen_type``: Type promotion (int32 -> int64, float32 -> float64, or a decimal
      with more digits and the same scale)
    - ``nullability_relaxed``: Make column nullable (safe)
    - ``nullability_tightened``: Make column required (breaking without default)

Any other type change is ``narrow_type``, which Iceberg can't make.

Example:
    Detect and apply schema migrations::

        from phlo_iceberg.schema_migrator import IcebergSchemaMigrator
        from phlo.capabilities.specs import NormalizedSchema, NormalizedField

        # Create migrator for specific branch
        migrator = IcebergSchemaMigrator(ref="main")

        # Define desired schema
        desired = NormalizedSchema(
            fields=[
                NormalizedField(name="id", dtype="int64", nullable=False),
                NormalizedField(name="name", dtype="string", nullable=True),
                NormalizedField(name="score", dtype="float64", nullable=True),
            ]
        )

        # Detect changes
        plan = migrator.diff_schema(table_name="raw.users", desired=desired)
        print(f"Changes: {len(plan.changes)}")
        print(f"Classification: {plan.classification}")

        # Apply if safe or approved
        if not plan.requires_approval:
            result = migrator.apply_plan(plan=plan)
            print(f"Applied {result['applied_count']} changes")
        else:
            print("Breaking changes require approval")
            # After review:
            # result = migrator.apply_plan(plan=plan, approved=True)

"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from phlo.capabilities.specs import FieldSpec, NormalizedSchema, SchemaChange, SchemaMigrationPlan
from phlo.hooks.emitters import SchemaMigrationEventContext, SchemaMigrationEventEmitter
from phlo.logging import get_logger
from phlo.schema_migration.planning import (
    SchemaMigrationInstructions,
    SchemaPlanningPolicy,
    classify_schema_change,
    decimal_size,
    is_wider_decimal,
    plan_schema_migration,
)
from pyiceberg.expressions import IsNull
from pyiceberg.table import Table
from pyiceberg.table.update.schema import UpdateSchema
from pyiceberg.types import (
    BinaryType,
    BooleanType,
    DateType,
    DecimalType,
    DoubleType,
    FloatType,
    IcebergType,
    IntegerType,
    LongType,
    StringType,
    TimestampType,
    TimestamptzType,
)

from phlo_iceberg.catalog import get_catalog
from phlo_iceberg.settings import get_settings

logger = get_logger(__name__)

_ICEBERG_TYPE_MAP: dict[type[IcebergType], str] = {
    StringType: "string",
    LongType: "int64",
    IntegerType: "int32",
    DoubleType: "float64",
    FloatType: "float32",
    BooleanType: "bool",
    TimestamptzType: "timestamptz",
    TimestampType: "timestamp",
    DateType: "date",
    BinaryType: "binary",
}

_SYSTEM_METADATA_FIELDS = {
    "_dlt_load_id",
    "_dlt_id",
    "_phlo_ingested_at",
    "_phlo_row_id",
    "_phlo_partition_date",
    "_phlo_run_id",
}


def _iceberg_promotes(current: str, desired: str) -> bool:
    """Whether Iceberg can change a column's type in place."""
    return (current, desired) in {
        ("int32", "int64"),
        ("float32", "float64"),
    } or is_wider_decimal(current, desired)


_REFUSED_TYPE_CHANGE = (
    "Iceberg can't make this type change: add a column of the new type, fill it from the "
    "old one, and drop the old one later."
)

ICEBERG_SCHEMA_POLICY = SchemaPlanningPolicy(
    change_classifications={"drop": "warning", "rename": "safe"},
    recommendations={
        "drop": "Dropped columns are recoverable via Iceberg snapshot rollback.",
        "narrow_type": _REFUSED_TYPE_CHANGE,
    },
    widens=_iceberg_promotes,
)


def _iceberg_type_to_dtype(iceberg_type: IcebergType) -> str:
    """Map a PyIceberg type instance to a canonical dtype string."""
    if isinstance(iceberg_type, DecimalType):
        return f"decimal({iceberg_type.precision},{iceberg_type.scale})"
    dtype = _ICEBERG_TYPE_MAP.get(type(iceberg_type))
    if dtype is not None:
        return dtype
    return str(iceberg_type)


@dataclass
class IcebergSchemaMigrator:
    """SchemaMigrator implementation for Iceberg-backed tables.
    Detects schema differences between a desired state and current table schema,
    classifies changes by impact level, and applies migrations with optional
    approval workflows.

    Iceberg's native capabilities allow safe operations like column rename
    and time-travel recovery for dropped columns.

    Example:
        Basic migration workflow::

            migrator = IcebergSchemaMigrator(ref="main")

            # Define target schema
            desired = NormalizedSchema(
                fields=[
                    NormalizedField(name="user_id", dtype="int64", nullable=False),
                    NormalizedField(name="email", dtype="string", nullable=True),
                    NormalizedField(name="created_at", dtype="timestamptz", nullable=False),
                ]
            )

            # Detect changes
            plan = migrator.diff_schema(
                table_name="raw.users",
                desired=desired
            )

            # Review and apply
            for change in plan.changes:
                print(f"{change.change_type}: {change.field_name} ({change.classification})")

            if plan.requires_approval:
                print("WARNING: Breaking changes detected!")
            else:
                result = migrator.apply_plan(plan=plan)
                print(f"Applied {result['applied_count']} changes")

    See Also:
        Phlo capabilities system for schema migration protocols.
    """

    ref: str = field(default_factory=lambda: get_settings().iceberg_default_ref)

    def supported_changes(self) -> set[str]:
        """Return the set of change types supported by Iceberg.
        Iceberg's native schema evolution supports safe renames, type
        widening, and nullability changes, but no other type change.

        Example:
            Check supported changes::

                migrator = IcebergSchemaMigrator()
                supported = migrator.supported_changes()
                print(f"Can rename columns: {'rename' in supported}")
        """
        return {
            "add",
            "drop",
            "rename",
            "widen_type",
            "reorder",
            "nullability_relaxed",
            "nullability_tightened",
        }

    def classify_change(self, change_type: str, **details: Any) -> str:
        """Classify a schema change by impact level.
        Iceberg-specific overrides:
        - ``rename``: Always "safe" (native rename support)
        - ``drop``: "warning" (data loss risk but recoverable via snapshots)
        - Other types: Delegate to default classifier

        Example:
            Classify individual changes::

                migrator = IcebergSchemaMigrator()

                # Safe operations
                assert migrator.classify_change("rename") == "safe"

                # Warning level
                assert migrator.classify_change("drop") == "warning"

                # Breaking without default
                assert migrator.classify_change("add", nullable=False, has_default=False) == "breaking"
        """
        return classify_schema_change(change_type, policy=ICEBERG_SCHEMA_POLICY, **details)

    def diff_schema(
        self,
        *,
        table_name: str,
        desired: NormalizedSchema,
        instructions: SchemaMigrationInstructions | None = None,
    ) -> SchemaMigrationPlan:
        """Compare desired schema against current table schema.
        Detects all differences between the desired schema and the current
        table schema, classifying each change by impact level.

        Detected changes:
            - Added columns (not in current schema)
            - Dropped columns (not in desired schema)
            - Type changes (widening or narrowing)
            - Nullability changes (relaxed or tightened)

        Example:
            Detect schema drift::

                migrator = IcebergSchemaMigrator()

                # Current table has columns: id (int), name (string)
                # Desired adds: email (string), changes id to int64
                desired = NormalizedSchema(
                    fields=[
                        NormalizedField(name="id", dtype="int64", nullable=False),
                        NormalizedField(name="name", dtype="string", nullable=True),
                        NormalizedField(name="email", dtype="string", nullable=True),
                    ]
                )

                plan = migrator.diff_schema(
                    table_name="raw.users",
                    desired=desired
                )

                print(f"Changes: {len(plan.changes)}")
                for change in plan.changes:
                    print(f"  {change.field_name}: {change.change_type} ({change.classification})")

                if plan.requires_approval:
                    print("Requires approval before applying")
        """
        catalog = get_catalog(ref=self.ref)
        table = catalog.load_table(table_name)
        current_schema = table.schema()

        # Metadata columns (_dlt_*, _phlo_*) are injected by the ingestion
        # pipeline and never appear in user-supplied schemas, so exclude them
        # or every diff would report them as dropped.
        current_fields: list[FieldSpec] = []
        for f in current_schema.fields:
            if f.name in _SYSTEM_METADATA_FIELDS:
                continue
            current_fields.append(
                FieldSpec(
                    name=f.name,
                    dtype=_iceberg_type_to_dtype(f.field_type),
                    nullable=f.required is False,
                )
            )

        plan = plan_schema_migration(
            table_name=table_name,
            current=NormalizedSchema(fields=current_fields),
            desired=desired,
            policy=ICEBERG_SCHEMA_POLICY,
            instructions=instructions,
        )

        emitter = SchemaMigrationEventEmitter(
            SchemaMigrationEventContext(table_name=table_name, tags={"backend": "iceberg"})
        )
        emitter.emit(
            status="planned",
            classification=plan.classification,
            change_count=len(plan.changes),
            changes=[asdict(c) for c in plan.changes],
        )

        return plan

    def apply_plan(self, *, plan: SchemaMigrationPlan, approved: bool = False) -> dict[str, Any]:
        """Execute a migration plan against the Iceberg catalog.
        Applies all changes in the plan using Iceberg's schema update API.
        Breaking changes require explicit approval via the ``approved`` flag.

        Supported operations:
            - Add column: ``update.add_column()```
            - Drop column: ``update.delete_column()```
            - Rename column: ``update.rename_column()```
            - Type change: ``update.update_column()```
            - Nullability: ``update.make_column_optional()`` / ``update.update_column()``

        ``reorder`` has no Iceberg operation here and is left out of the result.
        All changes commit together or not at all.

        Raises: ValueError when the plan contains breaking changes and ``approved`` is False,
        when Iceberg can't make a type change, when a column that would stop accepting nulls
        holds some, or when a required column is added to a table that has rows.
        Raises: Exception when any Iceberg catalog errors during update.
        Example:
            Apply safe changes automatically::

                plan = migrator.diff_schema(table_name="raw.users", desired=schema)

                if not plan.requires_approval:
                    result = migrator.apply_plan(plan=plan)
                    print(f"Applied {result['applied_count']} changes")
                else:
                    print("Manual approval required")

            Apply with approval::

                # After reviewing the plan...
                result = migrator.apply_plan(plan=plan, approved=True)
                print(f"Applied changes: {result['changes_applied']}")
        """
        if plan.requires_approval and not approved:
            raise ValueError(
                f"Plan for {plan.table_name} contains breaking changes and requires approval."
            )

        for change in plan.changes:
            if change.change_type == "narrow_type":
                raise ValueError(
                    f"Column {change.field_name} can't change from {change.old_value} to "
                    f"{change.new_value}. {_REFUSED_TYPE_CHANGE}"
                )

        catalog = get_catalog(ref=self.ref)
        table = catalog.load_table(plan.table_name)
        required = [c for c in plan.changes if c.change_type == "add" and not c.new_nullable]
        if required and table.scan(limit=1).to_arrow().num_rows:
            names = ", ".join(change.field_name for change in required)
            raise ValueError(
                f"Existing rows of {plan.table_name} hold no value for {names}, so it can't be "
                "added as required. Add it as nullable, fill it in, then make it required."
            )

        renamed = {
            change.new_value: change.old_value
            for change in plan.changes
            if change.change_type == "rename"
        }
        _refuse_existing_nulls(
            table,
            [
                renamed.get(change.field_name) or change.field_name
                for change in plan.changes
                if change.change_type == "nullability_tightened"
            ],
        )

        # Renames come first, so that a later change to a renamed column finds
        # it. Iceberg refuses to require a column unless incompatible changes
        # are allowed, and that would also let an unreadable type change
        # through, so tightening has a step of its own.
        steps = [
            (("rename",), False),
            (("add", "drop", "widen_type", "nullability_relaxed"), False),
            (("nullability_tightened",), True),
        ]
        applied_changes: list[SchemaChange] = []
        with table.transaction() as transaction:
            for change_types, allow_incompatible in steps:
                changes = [
                    change
                    for change in plan.changes
                    if ("nullability_tightened" if change in required else change.change_type)
                    in change_types
                ]
                if not changes:
                    continue
                with transaction.update_schema(
                    allow_incompatible_changes=allow_incompatible
                ) as update:
                    for change in changes:
                        _stage_change(update, change)
                applied_changes.extend(changes)
        applied = [f"{change.change_type}:{change.field_name}" for change in applied_changes]

        logger.info(
            "iceberg_schema_migration_applied",
            table_name=plan.table_name,
            applied_count=len(applied),
            changes=applied,
        )

        emitter = SchemaMigrationEventEmitter(
            SchemaMigrationEventContext(table_name=plan.table_name, tags={"backend": "iceberg"})
        )
        emitter.emit(
            status="applied",
            classification=plan.classification,
            change_count=len(applied),
            changes=[asdict(c) for c in applied_changes],
        )

        return {
            "status": "applied",
            "applied_count": len(applied),
            "changes_applied": applied,
        }

    def get_schema_history(self, *, table_name: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return snapshot-level schema history for a table.
        Retrieves Iceberg snapshots which capture schema state at each
        table modification. Includes metadata about operation type,
        timestamp, and parent snapshot relationships.

        Example:
            Review table history::

                history = migrator.get_schema_history(
                    table_name="raw.users",
                    limit=5
                )

                for snapshot in history:
                    ts = datetime.fromtimestamp(snapshot['timestamp_ms'] / 1000)
                    print(f"{ts}: {snapshot['summary']}")

        Note:
            Schema history is derived from Iceberg snapshots, which
            capture the entire table state including schema at each
            commit point.
        """
        catalog = get_catalog(ref=self.ref)
        table = catalog.load_table(table_name)

        snapshots = sorted(table.snapshots(), key=lambda s: s.timestamp_ms, reverse=True)
        results: list[dict[str, Any]] = []
        for snap in snapshots[:limit]:
            results.append(
                {
                    "snapshot_id": snap.snapshot_id,
                    "timestamp_ms": snap.timestamp_ms,
                    "summary": dict(snap.summary.additional_properties) if snap.summary else {},
                    "parent_id": snap.parent_snapshot_id,
                }
            )
        return results


# -- internal helpers --------------------------------------------------------


def _refuse_existing_nulls(table: Table, columns: list[str]) -> None:
    """Raise when a column that is about to become required already holds nulls."""
    for column in columns:
        nulls = table.scan(row_filter=IsNull(term=column), selected_fields=(column,), limit=1)
        if nulls.to_arrow().num_rows:
            raise ValueError(
                f"Column {column} holds nulls, so it cannot become required. "
                "Fill them in first, or keep the column nullable in the schema."
            )


def _stage_change(update: UpdateSchema, change: SchemaChange) -> None:
    """Add one planned change to an open Iceberg schema update."""
    name = change.field_name
    if change.change_type == "add":
        update.add_column(
            name,
            _dtype_to_iceberg_type(change.new_value or "string"),
            required=not change.new_nullable,
        )
    elif change.change_type == "drop":
        update.delete_column(name)
    elif change.change_type == "rename":
        update.rename_column(change.old_value or name, change.new_value or name)
    elif change.change_type == "widen_type":
        update.update_column(name, field_type=_dtype_to_iceberg_type(change.new_value or "string"))
    elif change.change_type == "nullability_relaxed":
        update.make_column_optional(name)
    elif change.change_type == "nullability_tightened":
        update.update_column(name, required=True)


_DTYPE_TO_ICEBERG: dict[str, type[IcebergType]] = {
    "string": StringType,
    "int64": LongType,
    "int32": IntegerType,
    "float64": DoubleType,
    "float32": FloatType,
    "bool": BooleanType,
    "timestamptz": TimestamptzType,
    "timestamp": TimestampType,
    "date": DateType,
    "binary": BinaryType,
}


def _dtype_to_iceberg_type(dtype: str) -> IcebergType:
    """Map a canonical dtype string back to a PyIceberg type instance."""
    if size := decimal_size(dtype):
        return DecimalType(*size)
    cls = _DTYPE_TO_ICEBERG.get(dtype)
    if cls is None:
        raise ValueError(f"Unsupported dtype for Iceberg conversion: {dtype}")
    return cls()
