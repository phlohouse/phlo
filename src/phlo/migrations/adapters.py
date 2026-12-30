"""Source adapters for data migration reads.

Adapters implement the SourceAdapter protocol: chunked row iteration,
config validation returning error strings, and an optional row-count
estimate. CSV is the only built-in; other types resolve at call time
from registered "data_migration_source" capabilities and are accepted
only if they satisfy the protocol.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.registry import get_capability_registry
from phlo.migrations.specs import SourceAdapter  # noqa: TC001  # reason: re-exported for callers

if TYPE_CHECKING:
    from collections.abc import Iterator

    from phlo.migrations.specs import MigrationSourceValue


class CsvSourceAdapter:
    """CSV source adapter implementation."""

    @property
    def source_type(self) -> str:
        """Return this adapter's source type identifier."""
        return "csv"

    def validate_config(self, source: MigrationSourceValue) -> list[str]:
        """Return configuration errors for a CSV migration source."""
        errors: list[str] = []
        if not source.path:
            errors.append("source.path is required for csv source")
            return errors
        csv_path = Path(source.path)
        if not csv_path.exists():
            errors.append(f"CSV file not found: {csv_path}")
        return errors

    def read_chunks(
        self,
        source: MigrationSourceValue,
        *,
        chunk_size: int = 50_000,
    ) -> Iterator[list[dict[str, Any]]]:
        """Yield CSV rows in chunks of at most chunk_size records."""
        if not source.path:
            raise ValueError("source.path is required for csv source")

        csv_path = Path(source.path)
        # Excel starts its UTF-8 files with a mark that is no part of the first name.
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            header = _header(csv_path, next(reader, []))
            buffer: list[dict[str, Any]] = []
            for row in reader:
                if not row:
                    continue
                if len(row) != len(header):
                    raise ValueError(
                        f"{csv_path}, line {reader.line_num}: the row has {len(row)} values and "
                        f"the header has {len(header)} names. A comma inside a value needs "
                        "quotes around that value."
                    )
                buffer.append(dict(zip(header, row, strict=True)))
                if len(buffer) >= chunk_size:
                    yield buffer
                    buffer = []
            if buffer:
                yield buffer

    def estimate_row_count(self, source: MigrationSourceValue) -> int | None:
        """Estimate source row count by counting physical lines minus the header.

        Quoted fields containing embedded newlines inflate the count, so treat
        the result as a progress hint rather than an exact total.
        """
        if not source.path:
            return None
        csv_path = Path(source.path)
        if not csv_path.exists():
            return None

        with csv_path.open("r", encoding="utf-8", newline="") as handle:
            line_count = sum(1 for _ in handle)
        return max(0, line_count - 1)


def _header(csv_path: Path, names: list[str]) -> list[str]:
    if not names:
        raise ValueError(f"{csv_path} is empty. The first line has to name the columns.")
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise ValueError(f"{csv_path} names a column more than once: {', '.join(twice)}")
    return names


_BUILTIN_ADAPTERS: dict[str, SourceAdapter] = {
    "csv": CsvSourceAdapter(),
}


def resolve_source_adapter(source_type: str) -> SourceAdapter | None:
    """Resolve a source adapter from built-ins and registered capabilities."""
    adapter = _BUILTIN_ADAPTERS.get(source_type)
    if adapter is not None:
        return adapter

    for spec in get_capability_registry().list("data_migration_source"):
        if spec.name != source_type:
            continue
        provider = spec.provider
        return provider if _is_source_adapter(provider) else None

    return None


def list_source_adapter_types() -> list[str]:
    """List all known source adapter types."""
    adapter_types = set(_BUILTIN_ADAPTERS.keys())
    for spec in get_capability_registry().list("data_migration_source"):
        adapter_types.add(spec.name)
    return sorted(adapter_types)


def _is_source_adapter(provider: Any) -> bool:
    return (
        hasattr(provider, "source_type")
        and hasattr(provider, "validate_config")
        and hasattr(provider, "read_chunks")
        and hasattr(provider, "estimate_row_count")
    )
