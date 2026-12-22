"""Built-in project template: scaffolds a minimal starter Phlo project.

MinimalTemplate is the base every other template composes. It writes
phlo.yaml, pyproject.toml, a README, and a .env.example that lists
secret variable names discovered from installed services — names only,
never values.
"""

from __future__ import annotations

from pathlib import Path

from phlo.cli.python_support import PROJECT_REQUIRES_PYTHON
from phlo.cli.templates.models import TemplateMetadata, TemplateRenderContext
from phlo.plugins.compose.artifacts import render_shared_gitignore


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def _build_env_example_content() -> str:
    """Build `.env.example`: secret variable names only, never values.

    The file documents which secrets each discovered service expects; real
    values belong in the project's secrets, set with `phlo secrets set NAME`.
    """
    from phlo.plugins.discovery.services import ServiceDiscovery

    lines = [
        "# Phlo Local Secrets Template",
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


# orjson 3.12.0 and later add PYSEC-2026-4404 (heap overflow in `dumps`) and no
# fixed release exists yet, so new projects start below it. The project owns this
# line and can drop it; phlo removes it from new scaffolds once a fix ships.
_SCAFFOLD_UV_TABLE = """[tool.uv]
# Hold orjson below 3.12 (PYSEC-2026-4404) until a fixed release ships.
constraint-dependencies = ["orjson<3.12"]
"""


def _pyproject_toml(project_name: str, required_packages: tuple[str, ...]) -> str:
    # A generated project runs the default stack, so it depends on phlo[defaults]
    # rather than bare phlo; otherwise `uv sync` installs no service plugins.
    packages = dict.fromkeys(
        "phlo[defaults]" if package == "phlo" else package for package in required_packages
    )
    dependencies = "\n".join(f'    "{package}",' for package in packages)
    return f"""[project]
name = "{project_name}"
version = "0.1.0"
description = "Phlo data workflows"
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
include = ["workflows*"]
exclude = ["contracts*", "data*", "plugins*", "tests*"]

{_SCAFFOLD_UV_TABLE}"""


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
        "- `phlo services init` - Generate local runtime files under `.phlo/`",
        "- `phlo services start` - Start the local stack",
        "- `phlo services status` - Check generated service state",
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
5. **Run the starter workflow:**
   ```bash
{rendered_template_commands}
   ```

   For daily partitioned assets, use a completed partition date rather than today's date.
"""

    _write_text(
        project_dir / "README.md",
        f"""# {project_name}

Phlo data workflows for {project_name}.

## Getting Started

1. **Install project dependencies** (Phlo and the default stack's plugins):
   ```bash
   uv sync
   ```

2. **Generate local runtime state:**
   ```bash
   uv run phlo services init
   ```

   Commit shared Compose and service configuration files under `.phlo/`.
   Local defaults live in `.phlo/overrides/.env`; credentials live in
   `.phlo/secrets/.env`. These directories are ignored by Git. Read or
   change a credential with `phlo secrets get NAME` and `phlo secrets set
   NAME`; `phlo secrets encrypt` encrypts them so they can be committed.
   Optional `.phlo/compose.windows.yaml`, `.phlo/compose.linux.yaml`, and
   `.phlo/compose.macos.yaml` apply only on that host OS (WSL uses Linux).
   Personal Compose overrides belong in `.phlo/overrides/compose.yaml`.
   Relative bind/build paths resolve from `.phlo/`; use `../` for project files.
   See the sharing lakehouses guide for examples.

3. **Start and inspect the local stack:**
   ```bash
   uv run phlo services start
   uv run phlo services status
   ```

4. **Verify setup health:**
   ```bash
   uv run phlo doctor
   ```

   Dagster is available at http://localhost:10006 when the default stack is running.
{template_section}
## Project Structure

```
{project_name}/
├── data/              # Local source data or examples
├── workflows/         # Workflow definitions
│   ├── ingestion/     # Data ingestion workflows
│   ├── schemas/       # Pandera validation schemas
│   └── transforms/dbt/ # dbt transformation models when enabled
├── plugins/           # Project-local plugin modules
├── contracts/         # Contract snapshots and migration inputs
└── tests/             # Workflow tests
```

## Commands

{rendered_commands}

## Documentation

- [Phlo Documentation](https://phlohouse.com/docs)
- [Ingest data guide](https://phlohouse.com/docs/guides/ingest-data)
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

- `workflows/` holds the assets and schemas; edit these.
- `phlo.yaml` configures the stack. `.phlo/` is generated from it and the installed packages.
- Credentials are in `.phlo/secrets/.env`; read one with `uv run phlo secrets get NAME`.

## Working safely

- Check the stack with `uv run phlo doctor` and `uv run phlo status`.
- Preview a run with `uv run phlo materialize ASSET --dry-run` before launching it.
- Debug a run with `uv run phlo logs --run RUN_ID` or `uv run phlo why ASSET`.
- Ask before deleting data, removing volumes or changing a production lakehouse.

If the Phlo MCP server (`phlo-mcp`) is connected, prefer its tools for inspecting assets, runs and lineage.
""",
    )

    from phlo.cli.commands.services.utils import PHLO_CONFIG_TEMPLATE

    _write_text(
        project_dir / "phlo.yaml",
        PHLO_CONFIG_TEMPLATE.format(
            name=project_name,
            description=f"{project_name} data workflows",
        ),
    )


class MinimalTemplate:
    """Project template generating the smallest runnable Phlo project skeleton."""

    metadata = TemplateMetadata(
        name="minimal",
        description="Empty Phlo project",
        required_packages=("phlo",),
        generated_paths=(
            "phlo.yaml",
            "pyproject.toml",
            ".env.example",
            ".gitignore",
            ".phlo/.gitignore",
            "README.md",
            "workflows/__init__.py",
            "tests/__init__.py",
        ),
        next_steps=("phlo services init", "phlo workflow create"),
    )

    def render(self, context: TemplateRenderContext) -> None:
        """Write the workflow/test package skeletons and common project files."""
        context.project_dir.mkdir(parents=True, exist_ok=True)
        workflows_dir = context.project_dir / "workflows"
        _write_text(workflows_dir / "__init__.py", '"""User workflows."""\n')
        _write_text(workflows_dir / "ingestion" / "__init__.py", '"""Ingestion workflows."""\n')
        _write_text(
            workflows_dir / "schemas" / "__init__.py",
            '"""Pandera validation schemas."""\n',
        )
        _write_text(context.project_dir / "tests" / "__init__.py", "")
        _write_common_project_files(
            context.project_dir, context.project_name, self.metadata.required_packages
        )
