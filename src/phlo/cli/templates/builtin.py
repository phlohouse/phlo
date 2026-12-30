"""Built-in project template: scaffolds a minimal starter phlo project.

MinimalTemplate is the base every other template composes. It writes
phlo.yaml, pyproject.toml, a README, and a .env.example that lists
secret variable names discovered from installed services — names only,
never values.
"""

from __future__ import annotations

import re
import unicodedata
from importlib import metadata
from typing import TYPE_CHECKING

from phlo.cli.python_support import PROJECT_REQUIRES_PYTHON
from phlo.cli.templates._readme import (
    DAGSTER_README_LINE,
    DBT_README_LINE,
    SERVICES_README_COMMANDS,
    SERVICES_README_STEPS,
)
from phlo.cli.templates.models import TemplateMetadata, TemplateRenderContext
from phlo.plugins.compose.artifacts import render_shared_gitignore
from phlo.plugins.compose.git_source import git_install

if TYPE_CHECKING:
    from pathlib import Path


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _build_env_example_content() -> str:
    """Build `.env.example`: secret variable names only, never values.

    The file documents which secrets each discovered service expects; real
    values belong in the project's secrets, set with `phlo secrets set NAME`.
    """
    from phlo.plugins.discovery.services import ServiceDiscovery

    lines = [
        "# phlo local secrets Template",
        "# `phlo services init` generates these; change one with `phlo secrets set NAME`.",
        "",
    ]

    discovery = ServiceDiscovery()
    services = discovery.discover()
    if not services:
        lines.append(
            "# No service plugins discovered; install service packages to populate secrets."
        )
        return "\n".join(lines) + "\n"

    for service in sorted(services.values(), key=lambda item: item.name):
        secrets = {key: cfg for key, cfg in service.env_vars.items() if cfg.get("secret") is True}
        if not secrets:
            continue
        lines.append(f"# {service.name}")
        for key in sorted(secrets.keys()):
            desc = secrets[key].get("description")
            if desc:
                lines.append(f"# {desc}")
            lines.append(f"{key}=")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _requirement(package: str) -> str:
    """What a new project depends on for ``package``: the same one that is installed here.

    A phlo installed from a git repository is newer than the one on PyPI, and may
    know things that one does not, so the project comes from that repository too.
    """
    # Templates are written for a lake on Dagster, which apply_stack swaps for the chosen
    # stack. With bare phlo, `uv sync` would install no plugins.
    name = "phlo[lake,dagster]" if package == "phlo" else package
    try:
        source = git_install(package)
    except metadata.PackageNotFoundError:
        return name
    if source is None:
        return name
    revision = f"@{source.requested}" if source.requested else ""
    folder = f"#subdirectory={source.folder}" if source.folder else ""
    return f"{name} @ git+{source.url}{revision}{folder}"


def _is_installed(name: str) -> bool:
    try:
        metadata.distribution(name)
        return True
    except metadata.PackageNotFoundError:
        return False


def package_name(project_name: str) -> str:
    """The name of the project's own Python package, which allows fewer letters than a folder.

    It is never the name of a package the project depends on: uv refuses such a project.
    """
    name = project_name
    if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?", name):
        plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
        name = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or "phlo"

    normalized = re.sub(r"[-_.]+", "-", name.lower())
    return f"{name}-project" if normalized == "phlo" or _is_installed(name) else name


def _pyproject_toml(project_name: str, required_packages: tuple[str, ...]) -> str:
    packages = dict.fromkeys(_requirement(package) for package in required_packages)
    dependencies = "\n".join(f'    "{package}",' for package in packages)
    return f"""[project]
name = "{package_name(project_name)}"
version = "0.1.0"
description = "phlo data pipelines"
requires-python = "{PROJECT_REQUIRES_PYTHON}"
dependencies = [
{dependencies}
]

[dependency-groups]
dev = [
    "pytest>=8.0",
    "ruff",
]

[tool.ruff]
line-length = 100
target-version = "py312"
extend-exclude = [".phlo"]

[tool.ruff.lint]
select = ["E", "F", "I"]

[tool.setuptools.packages.find]
include = ["domains*"]
exclude = ["contracts*", "data*", "plugins*", "tests*"]
"""


def _write_pyproject_toml(
    project_dir: Path, project_name: str, required_packages: tuple[str, ...]
) -> None:
    _write_text(project_dir / "pyproject.toml", _pyproject_toml(project_name, required_packages))


def _write_project_readme(
    project_dir: Path,
    project_name: str,
    *,
    template_commands: tuple[str, ...] = (),
) -> None:
    command_lines = [
        *SERVICES_README_COMMANDS,
        "- `phlo doctor` - Diagnose setup and service readiness",
        "- `phlo test` - Run project tests",
    ]
    command_lines.extend(f"- `{command}`" for command in template_commands)
    rendered_commands = "\n".join(command_lines)
    template_section = ""
    if template_commands:
        rendered_template_commands = "\n".join(
            f"   uv run {command}" for command in template_commands
        )
        template_section = f"""
5. **Run the starter pipeline:**
   ```bash
{rendered_template_commands}
   ```

   For daily partitioned assets, use a completed partition date rather than today's date.
"""

    _write_text(
        project_dir / "README.md",
        f"""# {project_name}

phlo data pipelines for {project_name}.

## Getting Started

1. **Install project dependencies** (phlo and the packages of its stack):
   ```bash
   uv sync
   ```

{SERVICES_README_STEPS}4. **Verify setup health:**
   ```bash
   uv run phlo doctor
   ```

   {DAGSTER_README_LINE}
{template_section}
## Project Structure

```
{project_name}/
├── data/              # Local source data or examples
├── domains/           # One folder for each topic, such as shop
│   └── shop/
│       ├── schemas.py # What the loaded tables must look like
│       ├── ingest/    # Loads
│       ├── transform/ # SQL models
│       ├── checks/    # Checks on the tables
│       ├── metrics/   # Metrics and dimensions
│       ├── reports/   # Reports
│       └── exports/   # Files sent to others
{DBT_README_LINE}
├── plugins/           # Project-local plugin modules
├── contracts/         # Promises about tables that others use
└── tests/             # Pipeline tests
```

## Commands

{rendered_commands}

## Documentation

- [phlo documentation](https://phlohouse.com/docs)
- [Write a load in Python](https://phlohouse.com/docs/guides/ingest-data)
""",
    )


def _write_common_project_files(
    project_dir: Path, project_name: str, required_packages: tuple[str, ...]
) -> None:
    _write_text(
        project_dir / ".env.example",
        _build_env_example_content(),
    )
    for local_dir in ("contracts", "data", "plugins"):
        (project_dir / local_dir).mkdir(exist_ok=True)
        _write_text(project_dir / local_dir / ".gitkeep", "")
    _write_pyproject_toml(project_dir, project_name, required_packages)
    _write_text(
        project_dir / ".gitignore",
        """.env
.env.local
__pycache__/
*.py[cod]
*$py.class
*.so
.Python
.venv/
venv/
*.egg-info/
dist/
build/
.pytest_cache/
.coverage
htmlcov/
.ruff_cache/
inbox/
""",
    )
    _write_text(project_dir / ".phlo" / ".gitignore", render_shared_gitignore([]))
    _write_project_readme(project_dir, project_name)
    _write_text(
        project_dir / "AGENTS.md",
        """# Agent instructions

This is a phlo lakehouse project. phlo is alpha software, so read the docs instead of answering from memory:

- https://phlohouse.com/llms.txt lists every page; add `.md` to a page URL for its Markdown.
- https://phlohouse.com/llms-full.txt is every page in one file, and https://phlohouse.com/skill.md is an agent skill for phlo.
- `uv run phlo <command> --help` and `uv run phlo commands --json` describe the installed commands.

## Where things are

- `domains/<domain>/` holds everything about one topic: `schemas.py`, `ingest/`, `transform/`, `checks/`, `metrics/`, `reports/` and `exports/`. Edit these.
- `domains/shared/` holds what belongs to no single domain.
- `phlo.yaml` configures the stack. `.phlo/` is generated from it and the installed packages.
- Credentials are in `.phlo/secrets/.env`; read one with `uv run phlo secrets get NAME`.

## Working safely

- Check the stack with `uv run phlo doctor` and `uv run phlo status`.
- Preview a run with `uv run phlo run ASSET --dry-run` before launching it.
- Look at the data with `uv run phlo query --tables` and `uv run phlo query "SELECT ..."`; it only reads.
- Use the project's own metrics when it has any: `uv run phlo semantic list`.
- Debug a run with `uv run phlo logs --run RUN_ID` or `uv run phlo why ASSET`.
- Ask before deleting data, removing volumes or changing a production lakehouse.

If the phlo MCP server (`phlo-mcp`) is connected, prefer its tools for inspecting assets, runs, lineage, metrics and tables.
""",
    )

    from phlo.cli.templates.project_config import project_config

    _write_text(
        project_dir / "phlo.yaml",
        project_config(project_name, f"{project_name} data pipelines"),
    )


class MinimalTemplate:
    """Project template generating the smallest runnable phlo project skeleton."""

    metadata = TemplateMetadata(
        name="minimal",
        description="Empty phlo project",
        required_packages=("phlo",),
        generated_paths=(
            "phlo.yaml",
            "pyproject.toml",
            ".env.example",
            ".gitignore",
            ".phlo/.gitignore",
            "README.md",
            "domains/__init__.py",
            "tests/__init__.py",
        ),
        next_steps=("phlo services init", "phlo pipeline create"),
    )

    def render(self, context: TemplateRenderContext) -> None:
        """Write the pipeline/test package skeletons and common project files."""
        context.project_dir.mkdir(parents=True, exist_ok=True)
        domains_dir = context.project_dir / "domains"
        _write_text(
            domains_dir / "__init__.py", '"""One folder for each domain of the project."""\n'
        )
        _write_text(context.project_dir / "tests" / "__init__.py", "")
        _write_common_project_files(
            context.project_dir, context.project_name, self.metadata.required_packages
        )
