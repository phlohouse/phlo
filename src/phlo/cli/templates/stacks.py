"""Data stacks a new project can start on: which providers it installs and selects.

A stack is orthogonal to the template: the template writes workflows, the
stack decides which ``phlo`` extra the project depends on and which capability
providers its phlo.yaml selects. ``lakehouse`` is the default Iceberg, Nessie,
MinIO and Trino stack; ``ducklake`` keeps tables as Parquet on local disk
(DuckLake) and queries them in-process (DuckDB), so the only services are
Dagster and its PostgreSQL.
"""

from __future__ import annotations

import re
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


# SQL transformation engines a new project can start on. dbt is the default
# and needs nothing extra; phlo-transform adds the phlo[transform] extra, selects
# it as the transformation provider and writes an empty workspace.
TRANSFORMS = ("dbt", "phlo-transform")

PHLO_TRANSFORM_WORKSPACE = """# Phlo Transform workspace. SQL models live in transforms/ or
# workflows/NAME/transforms/; each file is one model named after its path.
[transform]
default_materialization = "table"

# Map each source table to the Phlo asset that writes it, so Dagster draws the
# ingestion -> transform edge. For example:
# [phlo_transform.sources]
# "raw.events" = "dlt_events"
"""

PHLO_TRANSFORM_CONFIG = """
# SQL transforms run on phlo-transform (phlo.toml) instead of dbt.
env:
  PHLO_TRANSFORMATION_PROVIDER: phlo-transform
"""


def _with_transform_env(text: str) -> str:
    """Return phlo.yaml text with the phlo-transform provider in its env block."""
    block = re.search(r"^env:[ \t]*(#.*)?$", text, re.MULTILINE)
    if block is None:
        if re.search(r"^env:", text, re.MULTILINE):
            raise ValueError("The template's phlo.yaml has an inline env: value")
        return text.rstrip("\n") + "\n" + PHLO_TRANSFORM_CONFIG
    line = "  PHLO_TRANSFORMATION_PROVIDER: phlo-transform\n"
    return text[: block.end()] + "\n" + line + text[block.end() + 1 :]


def apply_transform(project_dir: Path, transform: str) -> None:
    """Set a freshly rendered project up for ``transform``."""
    if transform == "dbt":
        return
    if transform != "phlo-transform":
        raise ValueError(f"unknown transform engine {transform!r}")
    pyproject = project_dir / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    match = re.search(r'"phlo\[([^\]]*)\]"', text)
    if match is None:
        raise ValueError("The template's pyproject.toml does not depend on phlo[...]")
    extras = [*match.group(1).split(","), "transform"]
    pyproject.write_text(
        text.replace(match.group(0), f'"phlo[{",".join(dict.fromkeys(extras))}]"', 1),
        encoding="utf-8",
    )
    config = project_dir / "phlo.yaml"
    text = config.read_text(encoding="utf-8")
    config.write_text(_with_transform_env(text), encoding="utf-8")
    (project_dir / "phlo.toml").write_text(PHLO_TRANSFORM_WORKSPACE, encoding="utf-8")
    models = project_dir / "transforms"
    models.mkdir(exist_ok=True)
    (models / ".gitkeep").write_text("", encoding="utf-8")
