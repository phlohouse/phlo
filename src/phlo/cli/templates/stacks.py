"""Data stacks a new project can start on: which providers it installs and selects.

A stack is orthogonal to the template: the template writes pipelines, the
stack decides which ``phlo`` extra the project depends on, which capability
providers and services its phlo.yaml selects, and which orchestrator and SQL
transformation engine it starts with. Both of those can be swapped on any stack.

The names say how much there is to run. ``puddle``, the default, keeps DuckLake tables on
local disk and runs in phlo's own process, with no services. ``pond`` puts the
same lakehouse behind services several people can share: its catalogue in PostgreSQL
and its files in SeaweedFS. ``lake`` is Iceberg on MinIO with a
Nessie catalogue, queried by Trino.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CAPABILITIES_BLOCK = """capabilities:
  defaults:
    table_store: iceberg
    query_engine: trino
"""


@dataclass(frozen=True)
class ProjectStack:
    """What a stack gives a new project.

    ``name`` is also the ``phlo`` extra that installs its packages, without an
    orchestrator or phlo-transform: those have extras of their own.
    """

    name: str
    description: str
    # sqlglot's name for the SQL its query engine reads.
    dialect: str
    orchestrator: str
    transform: str
    capabilities: dict[str, str] = field(default_factory=dict)
    # Services phlo.yaml switches on, beyond those that start by default.
    services: tuple[str, ...] = ()
    # Settings under env: in phlo.yaml.
    env: dict[str, str] = field(default_factory=dict)
    # In the words of someone who chooses one: who it is for, how tables are kept,
    # where, and what answers questions.
    who: str = ""
    tables: str = ""
    files: str = ""
    answers: str = ""
    # Its catalogue keeps branches, so a run can check new data before anyone reads it.
    branches: bool = False

    def capabilities_block(self) -> str:
        lines = ["capabilities:", "  defaults:"]
        lines.extend(f"    {key}: {value}" for key, value in self.capabilities.items())
        return "\n".join(lines) + "\n"


_DUCKLAKE = {"table_store": "ducklake", "catalog": "ducklake", "query_engine": "duckdb"}

STACKS: dict[str, ProjectStack] = {
    "puddle": ProjectStack(
        name="puddle",
        description="One person on one machine, without Docker (DuckLake tables on disk, DuckDB)",
        dialect="duckdb",
        orchestrator="dbos",
        transform="phlo-transform",
        capabilities=_DUCKLAKE,
        who="One person on one machine",
        tables="DuckLake",
        files="A folder in the project",
        answers="DuckDB",
    ),
    "pond": ProjectStack(
        name="pond",
        description="A small team sharing one machine (DuckLake in PostgreSQL and SeaweedFS, DuckDB)",
        dialect="duckdb",
        orchestrator="dbos",
        transform="phlo-transform",
        capabilities=_DUCKLAKE,
        services=("seaweedfs",),
        # The stack's own PostgreSQL holds the lakehouse's catalogue.
        env={"DUCKLAKE_CATALOG": "postgres"},
        who="A small team sharing one machine",
        tables="DuckLake",
        files="SeaweedFS",
        answers="DuckDB",
    ),
    "lake": ProjectStack(
        name="lake",
        description="Many people and tools at once (Iceberg tables, Nessie, MinIO, Trino)",
        dialect="trino",
        orchestrator="dagster",
        transform="dbt",
        capabilities={"table_store": "iceberg", "catalog": "nessie", "query_engine": "trino"},
        who="Many people and tools at once",
        tables="Iceberg",
        files="MinIO",
        answers="Trino",
        branches=True,
    ),
}
DEFAULT_STACK = "puddle"
# Templates are written for a lake on Dagster; apply_stack turns that into the chosen stack.
_TEMPLATE_STACK = "lake"
_TEMPLATE_EXTRAS = (_TEMPLATE_STACK, "dagster")
# phlo[defaults] installs a lake on Dagster too. New projects name their stack instead.
_DEFAULTS_EXTRA = "defaults"


_PHLO_DEPENDENCY = re.compile(r"""(["'])phlo\[([^\]]*)\]([^"']*)\1""")


def _phlo_extras(pyproject: str) -> list[str]:
    """The project's phlo extras, with ``defaults`` spelled out."""
    match = _PHLO_DEPENDENCY.search(pyproject)
    names = [extra.strip() for extra in match.group(2).split(",")] if match else []
    return [
        extra
        for name in names
        for extra in (_TEMPLATE_EXTRAS if name == _DEFAULTS_EXTRA else (name,))
    ]


def _with_phlo_extras(pyproject: str, extras: Iterable[str]) -> str:
    """Return pyproject.toml text whose phlo dependency has ``extras``."""
    names = list(dict.fromkeys(extras))

    def install(match: re.Match[str]) -> str:
        quote, version = match.group(1), match.group(3)
        return f"{quote}phlo[{','.join(names)}]{version}{quote}"

    return _PHLO_DEPENDENCY.sub(install, pyproject, count=1)


def current_stack(pyproject: str) -> ProjectStack | None:
    """The one stack whose extra the project's pyproject.toml installs."""
    found = [STACKS[extra] for extra in dict.fromkeys(_phlo_extras(pyproject)) if extra in STACKS]
    return found[0] if len(found) == 1 else None


def switch_extras(
    pyproject: str, source: ProjectStack, target: ProjectStack, *, provider: str | None = None
) -> str:
    """Return pyproject.toml text that installs ``target`` instead of ``source``.

    ``provider`` is the transformation provider the project selected. dbt goes along
    unless that is phlo-transform: a project with both runs on dbt until it selects one.
    """
    extras = [target.name if extra == source.name else extra for extra in _phlo_extras(pyproject)]
    if _brings_dbt(target):
        # ast-grep-ignore: no-tool-name-check, reason: the choice made at phlo init, which these files are for
        extras = [extra for extra in extras if extra != "dbt"]
    elif _brings_dbt(source) and provider != "transform":
        extras.append("dbt")
    return _with_phlo_extras(pyproject, extras)


def _brings_dbt(stack: ProjectStack) -> bool:
    """Whether the stack's own extra installs dbt."""
    # ast-grep-ignore: no-tool-name-check, reason: the choice made at phlo init, which these files are for
    return stack.transform == "dbt"


def switch_config(
    config: Mapping[str, Any], source: ProjectStack, target: ProjectStack, orchestrator: str
) -> dict[str, Any]:
    """Return the project's settings for ``target``: its providers, settings and services.

    Everything the stack does not decide is kept. Raises ValueError
    when the project chose something else than ``source`` does: what it runs on is
    then not the stack that would be moved.
    """
    import copy

    changed = copy.deepcopy(dict(config))
    capabilities = changed.setdefault("capabilities", {})
    capabilities["defaults"] = _switched(
        capabilities.get("defaults") or {}, source.capabilities, target.capabilities, source.name
    )
    env = _switched(changed.get("env") or {}, source.env, target.env, source.name)
    services = _switched_services(
        changed.get("services") or {},
        _services_of(source, orchestrator),
        _services_of(target, orchestrator),
    )
    infrastructure = _switched(
        changed.get("infrastructure") or {},
        _infrastructure_of(source, orchestrator),
        _infrastructure_of(target, orchestrator),
        source.name,
    )
    for block, entries in (
        ("env", env),
        ("infrastructure", infrastructure),
        ("services", services),
    ):
        if entries:
            changed[block] = entries
        elif changed.get(block):  # Only the stack's own entries were in it.
            del changed[block]
    return changed


def _switched(
    chosen: dict[str, object], before: dict[str, str], after: dict[str, str], stack: str
) -> dict[str, object]:
    """``chosen`` with one stack's entries replaced by another's; ValueError for other values."""
    switched: dict[str, object] = {}
    for name, value in chosen.items():
        if name in before or name in after:
            if value is not None and value != before.get(name):
                raise ValueError(
                    f"phlo.yaml selects {name}: {value}, which is not part of the {stack} stack"
                )
            if name in after:
                switched[name] = after[name]
        else:
            switched[name] = value
    return {**switched, **{name: value for name, value in after.items() if name not in switched}}


def _infrastructure_of(stack: ProjectStack, orchestrator: str) -> dict[str, str]:
    """What phlo.yaml says services run with, when the project needs no containers."""
    return {"container_backend": "none"} if runs_here(orchestrator, stack.name) else {}


def _services_of(stack: ProjectStack, orchestrator: str) -> tuple[str, ...]:
    """The services phlo.yaml switches on for ``orchestrator`` on ``stack``."""
    service = _STACK_SERVICES.get(orchestrator)
    if service is None or runs_here(orchestrator, stack.name):
        return stack.services
    return (*stack.services, service)


def _switched_services(
    chosen: dict[str, object], before: tuple[str, ...], after: tuple[str, ...]
) -> dict[str, object]:
    """``chosen`` with one stack's services off and another's on, their settings kept."""
    switched = dict(chosen)
    listed = switched.get("enabled")
    if isinstance(listed, list):  # The short form: services: {enabled: [name, ...]}.
        switched["enabled"] = [name for name in listed if name not in before]
    for name in before:
        if name not in after:
            entry = _without_enabled(switched.pop(name, None))
            if entry:
                switched[name] = entry
    for name in after:
        switched[name] = {"enabled": True, **_without_enabled(switched.get(name))}
    return switched


def _without_enabled(entry: object) -> dict[str, object]:
    settings = entry if isinstance(entry, dict) else {}
    return {key: value for key, value in settings.items() if key != "enabled"}


def _add_extras(project_dir: Path, *extras: str) -> None:
    """Add ``extras`` to the project's phlo dependency."""
    pyproject = project_dir / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    current = _phlo_extras(text)
    if not current:
        raise ValueError("The template's pyproject.toml does not depend on phlo[...]")
    pyproject.write_text(_with_phlo_extras(text, [*current, *extras]), encoding="utf-8")


def apply_stack(project_dir: Path, stack: ProjectStack, orchestrator: str | None = None) -> None:
    """Point a freshly rendered project at ``stack``'s packages, providers and services."""
    pyproject = project_dir / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    extras = _phlo_extras(text)
    if current_stack(text) is not STACKS[_TEMPLATE_STACK]:
        raise ValueError("The template's pyproject.toml does not depend on phlo[lake,dagster]")
    swapped = dict(
        zip(_TEMPLATE_EXTRAS, (stack.name, orchestrator or stack.orchestrator), strict=True)
    )
    chosen = [swapped.get(extra, extra) for extra in extras]
    # An unchanged choice keeps the dependency as the template wrote it: a template may pin
    # a release that has phlo[defaults] but not the newer stack extras.
    if chosen != extras:
        pyproject.write_text(_with_phlo_extras(text, chosen), encoding="utf-8")
    if stack.name == _TEMPLATE_STACK:
        return
    config = project_dir / "phlo.yaml"
    text = config.read_text(encoding="utf-8")
    if DEFAULT_CAPABILITIES_BLOCK not in text:
        raise ValueError("The template's phlo.yaml has no capability defaults to replace")
    text = text.replace(DEFAULT_CAPABILITIES_BLOCK, stack.capabilities_block())
    for key, value in stack.env.items():
        text = _with_env(text, key, value)
    for service in stack.services:
        text = _enable_service(text, service)
    config.write_text(text, encoding="utf-8")


# SQL transformation engines a new project can start on. dbt comes with a lake, and
# other stacks add it with the phlo[dbt] extra. phlo-transform adds the phlo[transform]
# extra, selects it as the transformation provider and writes an empty workspace.
TRANSFORMS = ("dbt", "phlo-transform")

PHLO_TRANSFORM_WORKSPACE = """# phlo-transform workspace. SQL models live in
# domains/<domain>/transform/<schema>/<table>.sql, one model in each file.
[transform]
default_materialization = "table"
"""


def apply_transform(project_dir: Path, transform: str) -> None:
    """Set a freshly rendered project up for ``transform``."""
    # ast-grep-ignore: no-tool-name-check, reason: the choice made at phlo init, which these files are for
    if transform == "dbt":
        stack = current_stack((project_dir / "pyproject.toml").read_text(encoding="utf-8"))
        if stack is None or not _brings_dbt(stack):
            _add_extras(project_dir, "dbt")
        return
    # ast-grep-ignore: no-tool-name-check, reason: the choice made at phlo init, which these files are for
    if transform != "phlo-transform":
        raise ValueError(f"unknown transform engine {transform!r}")
    _add_extras(project_dir, "transform")
    config = project_dir / "phlo.yaml"
    text = config.read_text(encoding="utf-8")
    config.write_text(
        _with_env(text, "PHLO_TRANSFORMATION_PROVIDER", "phlo-transform"), encoding="utf-8"
    )
    (project_dir / "phlo.toml").write_text(PHLO_TRANSFORM_WORKSPACE, encoding="utf-8")
    from phlo.cli.templates._readme import DBT_README_LINE, TRANSFORM_README_LINE

    readme = project_dir / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8").replace(DBT_README_LINE, TRANSFORM_README_LINE),
        encoding="utf-8",
    )


# Orchestrators a new project can start on, each with a phlo extra of its name, so
# only one orchestrator's services join the stack.
ORCHESTRATORS = ("dagster", "airflow", "dbos")
# An orchestrator that runs assets on this machine, by the stack it does that on: the one
# whose data is on this machine too. Other stacks' services are reached from inside Docker,
# so there the project enables the orchestrator's service.
_RUNS_HERE = {"dbos": "puddle"}
_STACK_SERVICES = {"dbos": "dbos-worker"}


def _with_env(text: str, key: str, value: str) -> str:
    """Return phlo.yaml text with ``key: value`` in its env block."""
    block = re.search(r"^env:[ \t]*(#.*)?$", text, re.MULTILINE)
    if block is None:
        if re.search(r"^env:", text, re.MULTILINE):
            raise ValueError("The template's phlo.yaml has an inline env: value")
        return text.rstrip("\n") + f"\nenv:\n  {key}: {value}\n"
    line = f"  {key}: {value}\n"
    return text[: block.end()] + "\n" + line + text[block.end() + 1 :]


def runs_here(orchestrator: str, stack: str) -> bool:
    """Whether assets run on this machine, so a project needs no services."""
    return _RUNS_HERE.get(orchestrator) == stack


def can_run_here(stack: str) -> bool:
    """Whether the stack needs no containers with at least one orchestrator."""
    return stack in _RUNS_HERE.values()


def _enable_service(text: str, service: str) -> str:
    """Return phlo.yaml text that adds ``service`` to the project's stack."""
    entry = f"  {service}:\n    enabled: true\n"
    block = re.search(r"^services:[ \t]*(\{\}[ \t]*)?(#.*)?$", text, re.MULTILINE)
    if block is None:
        if re.search(r"^services:", text, re.MULTILINE):
            raise ValueError("The template's phlo.yaml has an inline services: value")
        return text.rstrip("\n") + f"\n\nservices:\n{entry}"
    return text[: block.start()] + "services:\n" + entry + text[block.end() + 1 :]


_WITHOUT_CONTAINERS = """

# Services you add (`phlo services add observatory`) run as processes on this machine.
infrastructure:
  container_backend: none
"""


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
        "- `phlo run ASSET` - Build an asset now\n"
        "- `phlo worker` - Run the project's schedules\n"
        "- `phlo status` - Show the latest run of each asset",
    )
    readme.write_text(text, encoding="utf-8")


def apply_orchestrator(project_dir: Path, orchestrator: str, stack: str) -> None:
    """Select ``orchestrator`` in a project whose stack was applied with it."""
    from phlo.orchestrators.selection import DEFAULT_ORCHESTRATOR

    if orchestrator == DEFAULT_ORCHESTRATOR:
        return  # The templates are written for it.
    if orchestrator not in ORCHESTRATORS:
        raise ValueError(f"unknown orchestrator {orchestrator!r}")
    _rewrite_readme(project_dir / "README.md", orchestrator, stack)
    config = project_dir / "phlo.yaml"
    text = _with_env(config.read_text(encoding="utf-8"), "PHLO_ORCHESTRATOR", orchestrator)
    if runs_here(orchestrator, stack):
        text = text.rstrip("\n") + _WITHOUT_CONTAINERS
    elif orchestrator in _STACK_SERVICES:
        text = _enable_service(text, _STACK_SERVICES[orchestrator])
    config.write_text(text, encoding="utf-8")


_WRITE_AUDIT_PUBLISH = """
# Every run writes to a private copy first, and puts it live when its checks pass.
# Start runs with `phlo run`, a schedule or Observatory.
wap:
  enabled: true
"""


def apply_write_audit_publish(project_dir: Path) -> None:
    """Turn write-audit-publish on in a freshly rendered project."""
    config = project_dir / "phlo.yaml"
    text = config.read_text(encoding="utf-8")
    if re.search(r"^wap:", text, re.MULTILINE):
        raise ValueError("The template's phlo.yaml already has a wap block")
    config.write_text(text.rstrip("\n") + "\n" + _WRITE_AUDIT_PUBLISH, encoding="utf-8")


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
    _add_extras(project_dir, store.extra)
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
