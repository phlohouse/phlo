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
    # The same packages without Dagster, for a project on another orchestrator.
    core_extra: str
    # sqlglot's name for the SQL its query engine reads.
    dialect: str
    capabilities: dict[str, str] = field(default_factory=dict)

    @property
    def extras(self) -> tuple[str, str]:
        return self.extra, self.core_extra

    def capabilities_block(self) -> str:
        lines = ["capabilities:", "  defaults:"]
        lines.extend(f"    {key}: {value}" for key, value in self.capabilities.items())
        return "\n".join(lines) + "\n"


STACKS: dict[str, ProjectStack] = {
    "lakehouse": ProjectStack(
        name="lakehouse",
        description="Iceberg tables on MinIO, Nessie catalogue, Trino queries",
        extra="defaults",
        core_extra="lakehouse-core",
        dialect="trino",
        capabilities={"table_store": "iceberg", "catalog": "nessie", "query_engine": "trino"},
    ),
    "ducklake": ProjectStack(
        name="ducklake",
        description="DuckLake tables on local disk, DuckDB queries; no storage services",
        extra="ducklake",
        core_extra="ducklake-core",
        dialect="duckdb",
        capabilities={"table_store": "ducklake", "catalog": "ducklake", "query_engine": "duckdb"},
    ),
}


_PHLO_DEPENDENCY = re.compile(r"""(["'])phlo\[([^\]]*)\]([^"']*)\1""")


def _phlo_extras(pyproject: str) -> list[str]:
    match = _PHLO_DEPENDENCY.search(pyproject)
    return [extra.strip() for extra in match.group(2).split(",")] if match else []


def current_stack(pyproject: str) -> ProjectStack | None:
    """The one stack whose extra the project's pyproject.toml installs."""
    extras = set(_phlo_extras(pyproject))
    found = [stack for stack in STACKS.values() if extras & set(stack.extras)]
    return found[0] if len(found) == 1 else None


def switch_extras(
    pyproject: str, source: ProjectStack, target: ProjectStack, *, keep_source: bool
) -> str:
    """Return pyproject.toml text that installs ``target`` (and still ``source``)."""
    paired = dict(zip(source.extras, target.extras, strict=True))
    extras: list[str] = []
    for extra in _phlo_extras(pyproject):
        if extra in paired:
            extras += [paired[extra], extra] if keep_source else [paired[extra]]
        else:
            extras.append(extra)

    def install(match: re.Match[str]) -> str:
        quote, version = match.group(1), match.group(3)
        return f"{quote}phlo[{','.join(dict.fromkeys(extras))}]{version}{quote}"

    return _PHLO_DEPENDENCY.sub(install, pyproject, count=1)


def switch_capabilities(config_text: str, source: ProjectStack, target: ProjectStack) -> str:
    """Return phlo.yaml text that selects ``target``'s providers, comments kept.

    Raises ValueError when the project selects a provider that is not
    ``source``'s: what it runs on is then not the stack that would be moved.
    """
    import copy

    import yaml

    from phlo.config.yaml_blocks import render_changes

    config = yaml.safe_load(config_text) or {}
    changed = copy.deepcopy(config)
    selected = changed.setdefault("capabilities", {}).setdefault("defaults", {})
    for family in {**source.capabilities, **target.capabilities}:
        chosen = selected.pop(family, None)
        if chosen is not None and chosen != source.capabilities.get(family):
            raise ValueError(
                f"phlo.yaml selects {family}: {chosen}, which is not part of the "
                f"{source.name} stack"
            )
    changed["capabilities"]["defaults"] = {**target.capabilities, **selected}
    return render_changes(config_text, changed)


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

# Map each source table to the Phlo asset that writes it, so the orchestrator
# runs ingestion before the transforms that read it. For example:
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
    match = re.search(r'"phlo\[([^\]]*)\]([^"]*)"', text)
    if match is None:
        raise ValueError("The template's pyproject.toml does not depend on phlo[...]")
    extras = [*match.group(1).split(","), "transform"]
    pyproject.write_text(
        text.replace(
            match.group(0), f'"phlo[{",".join(dict.fromkeys(extras))}]{match.group(2)}"', 1
        ),
        encoding="utf-8",
    )
    config = project_dir / "phlo.yaml"
    text = config.read_text(encoding="utf-8")
    config.write_text(_with_transform_env(text), encoding="utf-8")
    (project_dir / "phlo.toml").write_text(PHLO_TRANSFORM_WORKSPACE, encoding="utf-8")
    models = project_dir / "transforms"
    models.mkdir(exist_ok=True)
    (models / ".gitkeep").write_text("", encoding="utf-8")


# Orchestrators a new project can start on. Dagster is the default and comes
# with each stack's extra; another orchestrator swaps the stack's extra for its
# orchestrator-free twin (``<stack>-core``) plus the orchestrator's own extra,
# so only one orchestrator's services join the stack.
ORCHESTRATORS = ("dagster", "airflow", "dbos")
# An orchestrator that runs assets on this machine, by the stack it does that on (its
# default): the one whose data is on this machine too. Other stacks' services are reached
# from inside Docker, so there the project enables the orchestrator's service.
_RUNS_HERE = {"dbos": "ducklake"}
_STACK_SERVICES = {"dbos": "dbos-worker"}
_CORE_EXTRAS = {stack.extra: stack.core_extra for stack in STACKS.values()}


def _with_env(text: str, key: str, value: str) -> str:
    """Return phlo.yaml text with ``key: value`` in its env block."""
    block = re.search(r"^env:[ \t]*(#.*)?$", text, re.MULTILINE)
    if block is None:
        if re.search(r"^env:", text, re.MULTILINE):
            raise ValueError("The template's phlo.yaml has an inline env: value")
        return text.rstrip("\n") + f"\nenv:\n  {key}: {value}\n"
    line = f"  {key}: {value}\n"
    return text[: block.end()] + "\n" + line + text[block.end() + 1 :]


def stack_for(orchestrator: str, stack: str | None) -> str:
    """The stack to start on: the one asked for, else the orchestrator's default."""
    return stack or _RUNS_HERE.get(orchestrator, next(iter(STACKS)))


def runs_here(orchestrator: str, stack: str) -> bool:
    """Whether assets run on this machine, so a project needs no services."""
    return _RUNS_HERE.get(orchestrator) == stack


def _enable_service(text: str, service: str) -> str:
    """Return phlo.yaml text that adds ``service`` to the project's stack."""
    entry = f"  {service}:\n    enabled: true\n"
    block = re.search(r"^services:[ \t]*(\{\}[ \t]*)?(#.*)?$", text, re.MULTILINE)
    if block is None:
        if re.search(r"^services:", text, re.MULTILINE):
            raise ValueError("The template's phlo.yaml has an inline services: value")
        return (
            text.rstrip("\n")
            + f"\n\n# Runs the project's assets and schedules.\nservices:\n{entry}"
        )
    return text[: block.start()] + "services:\n" + entry + text[block.end() + 1 :]


_STACK_README_LINES = {
    "airflow": "Airflow is available at http://localhost:10016 when the stack is running.",
    "dbos": "Assets and schedules run in the stack's `dbos-worker` container; follow it with "
    "`uv run phlo services logs dbos-worker`.",
}


def _rewrite_readme(readme: Path, orchestrator: str, stack: str) -> None:
    """Describe the project's own orchestrator where the README describes Dagster."""
    from phlo.cli.templates._readme import (
        DAGSTER_README_LINE,
        SERVICES_README_COMMANDS,
        SERVICES_README_STEPS,
    )

    text = readme.read_text(encoding="utf-8") if readme.exists() else ""
    if DAGSTER_README_LINE not in text or SERVICES_README_STEPS not in text:
        return  # The template wrote a README of its own.
    if not runs_here(orchestrator, stack):
        line = _STACK_README_LINES[orchestrator]
        readme.write_text(text.replace(DAGSTER_README_LINE, line), encoding="utf-8")
        return
    text = text.replace(SERVICES_README_STEPS, "").replace(
        DAGSTER_README_LINE,
        "Assets run on this machine, without Docker. `uv run phlo worker` runs the "
        "project's schedules\n   for as long as it is up.",
    )
    text = text.replace("4. **Verify", "2. **Verify").replace("5. **Run the", "3. **Run the")
    text = text.replace(
        "\n".join(SERVICES_README_COMMANDS),
        "- `phlo materialize ASSET` - Build an asset now\n"
        "- `phlo worker` - Run the project's schedules\n"
        "- `phlo status` - Show the latest run of each asset",
    )
    readme.write_text(text, encoding="utf-8")


def apply_orchestrator(project_dir: Path, orchestrator: str, stack: str = "lakehouse") -> None:
    """Set a freshly rendered project up to run on ``orchestrator``."""
    if orchestrator == "dagster":
        return
    if orchestrator not in ORCHESTRATORS:
        raise ValueError(f"unknown orchestrator {orchestrator!r}")
    pyproject = project_dir / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    match = re.search(r'"phlo\[([^\]]*)\]([^"]*)"', text)
    if match is None:
        raise ValueError("The template's pyproject.toml does not depend on phlo[...]")
    extras = [_CORE_EXTRAS.get(extra.strip(), extra.strip()) for extra in match.group(1).split(",")]
    if not any(extra in _CORE_EXTRAS.values() for extra in extras):
        raise ValueError("The template's phlo extra has no orchestrator-free twin")
    extras.append(orchestrator)
    pyproject.write_text(
        text.replace(
            match.group(0), f'"phlo[{",".join(dict.fromkeys(extras))}]{match.group(2)}"', 1
        ),
        encoding="utf-8",
    )
    _rewrite_readme(project_dir / "README.md", orchestrator, stack)
    config = project_dir / "phlo.yaml"
    text = _with_env(config.read_text(encoding="utf-8"), "PHLO_ORCHESTRATOR", orchestrator)
    if orchestrator in _STACK_SERVICES and not runs_here(orchestrator, stack):
        text = _enable_service(text, _STACK_SERVICES[orchestrator])
    config.write_text(text, encoding="utf-8")


# Object stores outside the stack a new project can start on, by URL scheme:
# the provider phlo.yaml names, the phlo extra that installs it, and the project
# secrets it reads its credentials from.
@dataclass(frozen=True)
class ProjectObjectStore:
    """How ``phlo init --object-store <url>`` sets a project up for one kind of bucket."""

    provider: str
    extra: str
    secrets: tuple[str, ...]
    needs_region: bool = False
    # How each secret is set, when a plain prompt does not suit it (a key file).
    secret_commands: tuple[str, ...] = ()

    def secret_steps(self) -> tuple[str, ...]:
        """The commands that put the bucket's credentials in."""
        return self.secret_commands or tuple(f"phlo secrets set {name}" for name in self.secrets)


OBJECT_STORES: dict[str, ProjectObjectStore] = {
    "s3": ProjectObjectStore(
        provider="s3",
        extra="s3",
        secrets=("S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"),
        needs_region=True,
    ),
    "gs": ProjectObjectStore(
        provider="gcs",
        extra="gcs",
        secrets=("GCS_SERVICE_ACCOUNT_KEY",),
        # The service account's JSON key, on one line.
        secret_commands=("jq -c . key.json | phlo secrets set GCS_SERVICE_ACCOUNT_KEY --stdin",),
    ),
    "abfss": ProjectObjectStore(
        provider="azure",
        extra="azure",
        secrets=("AZURE_STORAGE_ACCOUNT_KEY",),
    ),
}


def object_store_for(location: str) -> ProjectObjectStore:
    """Return the object store a bucket URL names; ValueError for an unknown scheme."""
    from phlo.config.object_store import parse_location

    parse_location(location)
    scheme = location.split("://", 1)[0]
    if scheme not in OBJECT_STORES:
        known = ", ".join(f"{name}://" for name in OBJECT_STORES)
        raise ValueError(f"--object-store takes a {known} URL, got {location!r}")
    return OBJECT_STORES[scheme]


def apply_object_store(project_dir: Path, location: str, region: str | None = None) -> None:
    """Keep a freshly rendered project's data in the bucket at ``location``.

    Adds the provider's extra to the project's phlo dependency and writes the
    ``object_store`` block, which replaces the bundled MinIO everywhere.
    """
    store = object_store_for(location)
    if region and not store.needs_region:
        raise ValueError(f"--region does not apply to {location.split('://', 1)[0]}:// buckets")
    if store.needs_region and not region:
        raise ValueError(f"--region is required with {location}, for example --region eu-west-2")
    pyproject = project_dir / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    match = re.search(r'"phlo\[([^\]]*)\]([^"]*)"', text)
    if match is None:
        raise ValueError("The template's pyproject.toml does not depend on phlo[...]")
    extras = [*match.group(1).split(","), store.extra]
    pyproject.write_text(
        text.replace(
            match.group(0), f'"phlo[{",".join(dict.fromkeys(extras))}]{match.group(2)}"', 1
        ),
        encoding="utf-8",
    )
    lines = [
        "",
        "# Tables and staged files live in this bucket, outside the stack, instead of",
        "# the bundled MinIO. Its credentials are project secrets:",
        *(f"#   {command}" for command in store.secret_steps()),
        "object_store:",
        f"  provider: {store.provider}",
        f"  location: {location.strip()}",
    ]
    if region:
        lines.append(f"  region: {region.strip()}")
    config = project_dir / "phlo.yaml"
    text = config.read_text(encoding="utf-8").rstrip("\n")
    config.write_text(text + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
