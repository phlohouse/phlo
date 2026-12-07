"""Data stacks a new project can start on: which providers it installs and selects.

A stack is orthogonal to the template: the template writes workflows, the
stack decides which ``phlo`` extra the project depends on and which capability
providers its phlo.yaml selects. ``lakehouse`` is the default Iceberg, Nessie,
MinIO and Trino stack; ``ducklake`` keeps tables as Parquet on local disk
(DuckLake) and queries them in-process (DuckDB), so the only services are
Dagster and its PostgreSQL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CAPABILITIES_BLOCK = """capabilities:
  defaults:
    table_store: iceberg
    query_engine: trino
"""


@dataclass(frozen=True)
class ProjectStack:
    """The package extra and capability selection a stack gives a new project."""

    name: str
    description: str
    extra: str
    capabilities: dict[str, str] = field(default_factory=dict)

    def capabilities_block(self) -> str:
        lines = ["capabilities:", "  defaults:"]
        lines.extend(f"    {key}: {value}" for key, value in self.capabilities.items())
        return "\n".join(lines) + "\n"


STACKS: dict[str, ProjectStack] = {
    "lakehouse": ProjectStack(
        name="lakehouse",
        description="Iceberg tables on MinIO, Nessie catalogue, Trino queries",
        extra="defaults",
    ),
    "ducklake": ProjectStack(
        name="ducklake",
        description="DuckLake tables on local disk, DuckDB queries; no storage services",
        extra="ducklake",
        capabilities={"table_store": "ducklake", "catalog": "ducklake", "query_engine": "duckdb"},
    ),
}


def apply_stack(project_dir: Path, stack: ProjectStack) -> None:
    """Point a freshly rendered project at ``stack``'s extra and providers."""
    if stack.name == "lakehouse":
        return
    pyproject = project_dir / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    if '"phlo[defaults]"' not in text:
        raise ValueError("The template's pyproject.toml does not depend on phlo[defaults]")
    pyproject.write_text(
        text.replace('"phlo[defaults]"', f'"phlo[{stack.extra}]"'), encoding="utf-8"
    )
    config = project_dir / "phlo.yaml"
    text = config.read_text(encoding="utf-8")
    if DEFAULT_CAPABILITIES_BLOCK not in text:
        raise ValueError("The template's phlo.yaml has no capability defaults to replace")
    config.write_text(
        text.replace(DEFAULT_CAPABILITIES_BLOCK, stack.capabilities_block()), encoding="utf-8"
    )
