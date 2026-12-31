#!/usr/bin/env python3
"""Generate deterministic Markdown and JSON reference documentation."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import importlib.util
import inspect
import json
import os
import re
import sys
import tempfile
import tomllib
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from functools import lru_cache
from importlib.metadata import distribution, packages_distributions
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("delete", "get", "head", "options", "patch", "post", "put", "trace")


def roots(root: Path) -> list[Path]:
    return [root / "src", *sorted((root / "packages").glob("*/src"))]


def prepare_imports(root: Path) -> None:
    for path in reversed(roots(root)):
        value = str(path)
        if value not in sys.path:
            sys.path.insert(0, value)


def safe(value: object) -> object:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {
            str(key): safe(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, set | frozenset):
        return sorted((safe(item) for item in value), key=repr)
    if isinstance(value, tuple | list):
        return [safe(item) for item in value]
    if callable(value):
        return f"<factory:{getattr(value, '__qualname__', type(value).__name__)}>"
    return repr(value)


def cell(value: object) -> str:
    if value is None:
        return "none"
    if value == "":
        return '""'
    text = (
        value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False)
    )
    return text.replace("|", "\\|").replace("\n", " ")


def _parameter_default(parameter: Any, context: Any) -> object:
    """Return the default a command receives for ``parameter``.

    Click 8.5 leaves an unset flag's default as a sentinel; the command still
    receives the flag's off value, so document that instead.
    """
    default = parameter.default
    if getattr(parameter, "is_flag", False) and getattr(default, "name", None) == "UNSET":
        return parameter.get_default(context)
    return default


def cli_docs(root: Path) -> tuple[dict[str, object], str]:
    prepare_imports(root)
    try:
        import click

        from phlo.cli.commands.commands import commands_of, describe_commands
        from phlo.cli.contract import GlobalOption
        from phlo.cli.main import cli
    except Exception as exc:
        raise RuntimeError(f"Cannot load the CLI contract: {exc}") from exc
    commands = describe_commands(cli)
    concrete: dict[str, Any] = {}
    owners: dict[str, str] = {}
    # The editable root install records no top-level modules, so name it explicitly.
    distributions = {"phlo": ["phlo"], **packages_distributions()}

    def visit(command: Any, path: list[str], owner: str) -> None:
        """Record each command and the distribution whose module defines its callback."""
        module = getattr(command.callback, "__module__", "")
        owner = distributions.get(module.partition(".")[0], [owner])[0]
        concrete[" ".join(path)] = command
        owners[" ".join(path)] = owner
        for name, child in commands_of(command) if isinstance(command, click.Group) else ():
            visit(child, [*path, name], owner)

    visit(cli, ["phlo"], "phlo")
    for command in commands:
        command["package"] = owners[command["command"]]
        concrete_command = concrete[command["command"]]
        context = click.Context(concrete_command)
        described = [
            param for param in concrete_command.params if not isinstance(param, GlobalOption)
        ]
        for parameter, actual in zip(command["parameters"], described, strict=True):
            parameter.update(
                default=safe(_parameter_default(actual, context)), envvar=safe(actual.envvar)
            )
    commands.sort(key=lambda item: item["command"])
    data: dict[str, object] = {
        "schema_version": 1,
        "command_count": len(commands),
        "commands": commands,
    }
    return data, cli_markdown(commands, concrete)


def _usage(command: Mapping[str, Any], concrete: Any) -> str:
    """One line showing how to type the command."""
    parts = [command["command"]]
    if any(item["kind"] == "option" for item in command["parameters"]):
        parts.append("[OPTIONS]")
    for item in command["parameters"]:
        if item["kind"] == "argument":
            name = item["name"].upper() + ("..." if item["nargs"] == -1 else "")
            parts.append(name if item["required"] else f"[{name}]")
    if command["kind"] == "group" and getattr(concrete, "commands", None):
        parts.append("COMMAND [ARGS]...")
    return " ".join(parts)


def _prose(text: str) -> str:
    """Put placeholders such as ``<table>`` and ``{name}`` in code spans.

    Markdown takes a bare ``<table>`` for an HTML tag, so readers would not see it.
    """
    parts = re.split(r"(`[^`]*`)", text)
    # A token ends before closing punctuation; "..." stays part of it.
    parts[::2] = [
        re.sub(r"[^\s()]*[<{][^\s()]*(?<![,;:])(?<![^.]\.)", r"`\g<0>`", part)
        for part in parts[::2]
    ]
    return "".join(parts)


def _help_text(concrete: Any) -> str:
    """The command's full help, with Click's literal-block markers removed."""
    text = inspect.cleandoc(concrete.help or "").split("\f")[0].replace("\b\n", "").strip()
    if "\n" not in text:
        return _prose(text)
    # Tildes, so a Markdown example inside the help does not close the block.
    # (The published site's converter shortens a longer backtick fence.)
    fence = "~~~" if "```" in text else "```"
    return f"{fence}text\n{text}\n{fence}"


def _option_row(item: Mapping[str, Any]) -> str:
    names = [*item.get("options", []), *item.get("secondary_options", [])]
    label = ", ".join(f"`{name}`" for name in names) or f"`{item['name'].upper()}`"
    if item["kind"] == "option" and not item.get("is_flag"):
        label += f" `{item['type'].upper()}`"
    notes = [_prose(cell(item["help"])).rstrip(".") + "."] if item.get("help") else []
    if item.get("choices"):
        notes.append("One of " + ", ".join(f"`{choice}`" for choice in item["choices"]) + ".")
    if item.get("multiple"):
        notes.append("Repeatable.")
    if item["required"]:
        notes.append("Required.")
    if item.get("envvar"):
        notes.append(f"Environment: `{cell(item['envvar'])}`.")
    default = item.get("default")
    shown = (
        default is not None
        and default is not False
        and default != []
        and default != ""
        and not str(default).startswith("Sentinel.")
        and not str(default).startswith("<factory:")
    )
    return f"| {label} | {' '.join(notes)} | {f'`{cell(default)}`' if shown else ''} |"


def cli_markdown(commands: Sequence[Mapping[str, Any]], concrete: Mapping[str, Any]) -> str:
    """Render the CLI contract for people and agents: usage, help, then parameters."""
    top_level = [item for item in commands if item["command"].count(" ") == 1]
    lines = [
        "# Commands",
        "",
        "<!-- Generated by scripts/generate_reference_docs.py. Do not edit this page directly. -->",
        "",
        f"Every command of the `phlo` CLI in a project that runs on Dagster, with all first-party packages installed: {len(commands)} command paths. "
        "Projects on [Airflow](../guides/run-phlo-on-airflow.md) or [DBOS](../guides/run-phlo-on-dbos.md) have their own `phlo run` and `phlo status`. "
        "Your project has the commands of the packages it installs, and `phlo <command> --help` shows them.",
        "",
        "`--json`, where a command supports it, prints one machine-readable result. "
        "[`generated/cli.json`](generated/cli.json) holds the commands, their options and what they need as JSON.",
        "",
        "| Command | What it does |",
        "| --- | --- |",
    ]
    lines += [
        f"| [`{item['command']}`](#{item['command'].replace(' ', '-')}) | {_prose(cell(item['description']))} |"
        for item in top_level
    ]
    lines.append("")
    for command in commands:
        name = command["command"]
        lines += [
            f"## `{name}`",
            "",
            _help_text(concrete[name]) or _prose(command["description"]) or "No description.",
            "",
            "```console",
            _usage(command, concrete[name]),
            "```",
            "",
        ]
        if command["capabilities"]["json"]:
            lines += ["Supports `--json`.", ""]
        if not command["parameters"]:
            continue
        lines += ["| Parameter | Description | Default |", "| --- | --- | --- |"]
        lines += [_option_row(item) for item in command["parameters"]]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


_SETTINGS_BASES = (
    "BaseConfig",
    "BaseSettings",
    "ProcessOverrides",
    "ProjectRootProcessSettings",
)


_SKIP_WALK_DIRS = frozenset({"__pycache__", "node_modules", "dist", ".output", ".git"})


def setting_candidates(root: Path) -> list[tuple[Path, str]]:
    found = []
    for source in roots(root):
        if not source.is_dir():
            continue
        for current, dirs, files in os.walk(source):
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_WALK_DIRS)
            current_path = Path(current)
            for filename in sorted(files):
                if not filename.endswith(".py"):
                    continue
                path = current_path / filename
                try:
                    text = path.read_text(encoding="utf-8")
                except OSError:
                    continue
                if not any(base in text for base in _SETTINGS_BASES):
                    continue
                try:
                    tree = ast.parse(text)
                except SyntaxError:
                    continue
                for node in tree.body:
                    if isinstance(node, ast.ClassDef) and any(
                        isinstance(base, ast.Name) and base.id in _SETTINGS_BASES
                        for base in node.bases
                    ):
                        found.append((path, node.name))
    return found


@lru_cache(maxsize=128)
def _package_name(project: Path) -> str:
    with project.open("rb") as file:
        return tomllib.load(file)["project"]["name"]


def module_details(root: Path, path: Path) -> tuple[str, str]:
    source = next(candidate for candidate in roots(root) if path.is_relative_to(candidate))
    module = ".".join(path.relative_to(source).with_suffix("").parts)
    project = (
        root / "pyproject.toml" if source == root / "src" else source.parent / "pyproject.toml"
    )
    return module, _package_name(project)


def setting_environment_names(model: Any, name: str, field: Any) -> list[str]:
    """Describe actual environment names, including aliases and case-insensitive keys."""
    from pydantic import AliasChoices, AliasPath

    alias = field.validation_alias or field.alias
    if isinstance(alias, AliasChoices):
        names = [item if isinstance(item, str) else str(item.path[0]) for item in alias.choices]
    elif isinstance(alias, AliasPath):
        names = [str(alias.path[0])]
    elif isinstance(alias, str):
        names = [alias]
    else:
        names = [str(model.model_config.get("env_prefix", "")) + name]
    if not model.model_config.get("case_sensitive", False):
        names = [item.upper() for item in names]
    return list(dict.fromkeys(names))


def service_settings(root: Path, known: set[str]) -> list[dict[str, Any]]:
    """The settings that only a service's container reads, from the ``env_vars`` of its YAML file."""
    from phlo.plugins._service_yaml import load_service_yaml

    found: dict[tuple[str, str], dict[str, Any]] = {}
    for path in sorted((root / "packages").glob("*/src/*/*.yaml")):
        manifest = load_service_yaml(path)
        if "name" not in manifest or "compose" not in manifest:
            continue
        for name, details in (manifest.get("env_vars") or {}).items():
            if name in known:
                continue
            secret = bool(details.get("secret"))
            found.setdefault(
                (path.parts[-4], name),
                {
                    "package": path.parts[-4],
                    "service": manifest["name"],
                    "name": name,
                    "environment_names": [name],
                    "required": False,
                    "secret": secret,
                    "default": None if secret else details.get("default"),
                    "description": details.get("description"),
                },
            )
    return [found[key] for key in sorted(found)]


def settings_docs(root: Path) -> tuple[dict[str, object], str]:
    prepare_imports(root)
    models = []
    for path, class_name in setting_candidates(root):
        module_name, package = module_details(root, path)
        model: dict[str, Any] = {
            "package": package,
            "module": module_name,
            "class": class_name,
            "source": str(path.relative_to(root)),
        }
        try:
            cls = getattr(importlib.import_module(module_name), class_name)
            fields = []
            inherited_fields = {}
            for name, field in sorted(cls.model_fields.items()):
                if name not in inspect.get_annotations(cls):
                    owner = next(
                        base for base in cls.__mro__[1:] if name in inspect.get_annotations(base)
                    )
                    inherited_fields[name] = f"{owner.__module__}.{owner.__name__}"
                    continue
                if field.default_factory in (list, dict, set, tuple):
                    default: object = safe(field.default_factory())
                elif field.default_factory is not None:
                    default = safe(field.default_factory)
                elif field.is_required():
                    default = "<required>"
                else:
                    default = safe(field.default)
                fields.append(
                    {
                        "name": name,
                        "alias": safe(field.validation_alias or field.alias or name),
                        "environment_names": setting_environment_names(cls, name, field),
                        "annotation": str(field.annotation).replace("typing.", ""),
                        "required": field.is_required(),
                        "default": default,
                        "description": field.description,
                    }
                )
            model.update(status="introspected", fields=fields, inherited_fields=inherited_fields)
        except Exception as exc:
            model.update(status="unavailable", fields=[], error=f"{type(exc).__name__}: {exc}")
        models.append(model)
    models.sort(key=lambda item: (item["package"], item["module"], item["class"]))
    field_count = sum(len(model["fields"]) for model in models)
    unavailable = sum(model["status"] != "introspected" for model in models)
    known = {
        name for model in models for field in model["fields"] for name in field["environment_names"]
    }
    services = service_settings(root, known)
    data: dict[str, object] = {
        "schema_version": 1,
        "model_count": len(models),
        "field_count": field_count,
        "unavailable_model_count": unavailable,
        "models": models,
        "service_settings": services,
    }
    lines = [
        "# All settings",
        "",
        "<!-- Generated by scripts/generate_reference_docs.py. Do not edit this page directly. -->",
        "",
        f"Every environment variable that phlo's packages and services read: {field_count + len(services)} of them, by package. Most projects need none. To find the few that matter for a job, start from the [how-to guides](../guides/index.md), and use this page to look one up.",
        "",
        "To set one for the project, add it to [`env` in `phlo.yaml`](configuration.md#env). Set a password with `uv run phlo secrets set NAME` instead. [Where settings come from](configuration.md#where-settings-come-from) says which value wins when one is set twice.",
        "",
        "- A setting that shows no default is not set unless you set it.",
        "- Several names in one row are the same setting. Use the first one.",
        "- Passwords shown here are for trying things out. `phlo services init` makes a real one for your project.",
        "",
    ]
    packages: dict[str, list[dict[str, Any]]] = {}
    for model in models:
        if model["status"] != "introspected":
            lines += [f"`{model['class']}` could not be read: `{cell(model['error'])}`", ""]
        packages.setdefault(model["package"], []).extend(model["fields"])
    for setting in services:
        packages.setdefault(setting["package"], []).append(setting)
    packages = dict(sorted(packages.items()))
    for package, package_fields in packages.items():
        if not package_fields:
            continue
        lines += [
            f"## `{package}`",
            "",
            "| Variable | What it does |",
            "| --- | --- |",
        ]
        rows = []
        for field in sorted(package_fields, key=lambda item: item["environment_names"]):
            names = ", ".join(f"`{cell(name)}`" for name in field["environment_names"])
            text = " ".join(filter(None, (_sentence(field["description"]), setting_default(field))))
            rows.append(f"| {names} | {cell(text)} |")
        # Two settings classes of a package may read the same variable.
        lines += [*dict.fromkeys(rows), ""]
    return data, "\n".join(lines).rstrip() + "\n"


def _sentence(text: str | None) -> str:
    """End a description with a full stop, so that the default can follow it."""
    text = (text or "").strip()
    return text if not text or text.endswith((".", "!", "?")) else f"{text}."


def setting_default(field: Mapping[str, Any]) -> str:
    """Say what a setting is when nobody sets it, the way a person would type it."""
    default = field["default"]
    if field["required"]:
        return "Required."
    if default in (None, "", [], {}, "SecretStr('')"):
        return ""
    if isinstance(default, bool):
        default = str(default).lower()
    elif isinstance(default, list):
        default = ",".join(str(item) for item in default)
    return f"Default: `{default}`."


# ADR 0053 decision 3: every /api/observatory route removed in 0.20.0, the
# /api/v1 routes that replace it (empty when none exists), and what a caller
# must change. Kept as the migration table for callers of the removed routes.
LEGACY_REPLACEMENTS: dict[str, tuple[tuple[str, ...], str]] = {
    "POST /api/observatory/actions": ((), ""),
    "GET /api/observatory/apis": ((), ""),
    "GET /api/observatory/asset-graph": (
        (),
        "`GET /api/v1/assets` returns each asset's dependencies.",
    ),
    "GET /api/observatory/asset-graph/impact": (
        ("GET /api/v1/assets/{asset_id}/neighbors",),
        "Use `direction=downstream`; `depth` is limited to 10. Requires `env`.",
    ),
    "GET /api/observatory/asset-graph/neighbors": (
        ("GET /api/v1/assets/{asset_id}/neighbors",),
        "The `asset_key` query parameter becomes the path. Requires `env`.",
    ),
    "GET /api/observatory/assets": (("GET /api/v1/assets",), "Requires `env`."),
    "GET /api/observatory/assets/{asset_id}": (
        ("GET /api/v1/assets/{asset_id}",),
        "Requires `env`.",
    ),
    "POST /api/observatory/assets/{asset_id}/backfill": (
        ("POST /api/v1/assets/{asset_id}/backfill",),
        "Requires `env`, `job_name` and an idempotency key. "
        "A live backfill requires `confirmed: true`.",
    ),
    "GET /api/observatory/assets/{asset_id}/materializations": (
        ("GET /api/v1/assets/{asset_id}/materializations",),
        "Requires `env`. Returns a page with `items` and `next_cursor`.",
    ),
    "POST /api/observatory/assets/{asset_id}/run": (
        ("POST /api/v1/assets/{asset_id}/run",),
        "Requires `env`, one of the asset's `job_name`s and an idempotency key.",
    ),
    "GET /api/observatory/assets/{asset_id}/partitions": (
        ("GET /api/v1/assets/{asset_id}/partitions",),
        "Requires `env`. Returns a page with `items` and `next_cursor`.",
    ),
    "GET /api/observatory/bi": ((), ""),
    "GET /api/observatory/branches": (("GET /api/v1/branches",), ""),
    "POST /api/observatory/branches/actions": (
        ("POST /api/v1/branches", "POST /api/v1/branches/{branch_name}/merge"),
        "Each branch action has its own route under `/api/v1/branches`.",
    ),
    "GET /api/observatory/branches/{branch_name}": (
        ("GET /api/v1/branches/{branch_name}",),
        "",
    ),
    "GET /api/observatory/capabilities": ((), ""),
    "GET /api/observatory/capability-inventory": ((), ""),
    "POST /api/observatory/contributing-rows/page": ((), ""),
    "POST /api/observatory/contributing-rows/query": ((), ""),
    "GET /api/observatory/dataset-production": ((), ""),
    "GET /api/observatory/dataset-workflow/config": ((), ""),
    "PUT /api/observatory/dataset-workflow/config": ((), ""),
    "GET /api/observatory/datasets": (
        ("GET /api/v1/data-products/declared",),
        "Lists the data products that the project's code declares.",
    ),
    "GET /api/observatory/datasets/facets": ((), ""),
    "GET /api/observatory/datasets/publishing-readiness": ((), ""),
    "GET /api/observatory/datasets/{dataset_id}": ((), ""),
    "GET /api/observatory/extension-manifests": (("GET /api/v1/extensions",), ""),
    "GET /api/observatory/extensions": ((), ""),
    "GET /api/observatory/extensions/{extension_id}": ((), ""),
    "GET /api/observatory/extensions/{name}/assets/{asset_path}": (
        ("GET /api/v1/extensions/{name}/assets/{asset_path}",),
        "",
    ),
    "GET /api/observatory/extensions/{name}/settings": (
        ("GET /api/v1/extensions/{name}/settings",),
        "",
    ),
    "PUT /api/observatory/extensions/{name}/settings": ((), ""),
    "GET /api/observatory/governance": ((), ""),
    "GET /api/observatory/logs": ((), ""),
    "GET /api/observatory/logs/facets": ((), ""),
    "GET /api/observatory/observability": ((), ""),
    "GET /api/observatory/operations": (
        ("GET /api/v1/operations",),
        "Project-scoped; returns `next_cursor`.",
    ),
    "GET /api/observatory/operations/{operation_id}": ((), ""),
    "GET /api/observatory/operations/{operation_id}/agent-context": (
        ("GET /api/v1/operations/{operation_id}/agent-context",),
        "",
    ),
    "GET /api/observatory/overview": (("GET /api/v1/overview",), ""),
    "POST /api/observatory/packages/install": (
        (
            "POST /api/v1/admin/packages/{package_name}/install-plan",
            "POST /api/v1/admin/packages/{package_name}/install",
        ),
        "Plan first, then apply the returned `plan` with its `plan_token` as "
        "`confirmation_token` and an `idempotency_key`.",
    ),
    "GET /api/observatory/preferences": ((), ""),
    "PUT /api/observatory/preferences": ((), ""),
    "GET /api/observatory/projects/{project_id}/runs/{run_id}/attempts/{attempt}/report": (
        ("GET /api/v1/projects/{project_id}/runs/{run_id}/attempts/{attempt}/report",),
        "Same handler and response.",
    ),
    "GET /api/observatory/quality": (
        ("GET /api/v1/quality-checks",),
        "Requires `env`. Returns pages with `items` and `next_cursor`.",
    ),
    "GET /api/observatory/quality/{check_id}": (
        ("GET /api/v1/assets/{asset_id}/checks",),
        "Checks are read per asset. Requires `env`.",
    ),
    "POST /api/observatory/query": (("POST /api/v1/queries",), ""),
    "GET /api/observatory/row-journey/{table_id}/{row_id}": ((), ""),
    "GET /api/observatory/runs": (
        ("GET /api/v1/runs", "GET /api/v1/search"),
        "Requires `env`. For the `q` filter, use `/api/v1/search` with `kind=run`.",
    ),
    "POST /api/observatory/runs/{run_id}/cancel": (
        ("POST /api/v1/runs/{run_id}/cancel",),
        "Requires `env`, `expected_status` and an idempotency key. "
        "A live cancel requires `dry_run: false` and `confirmed: true`.",
    ),
    "POST /api/observatory/runs/{run_id}/retry": (
        ("POST /api/v1/runs/{run_id}/retry",),
        "Requires `env`, `expected_status` and an idempotency key. "
        "A live retry requires `confirmed: true`; only `FROM_FAILURE` is supported.",
    ),
    "GET /api/observatory/runs/{run_id}/status": (
        ("GET /api/v1/runs/{run_id}",),
        "Requires `env`. The run detail includes its status.",
    ),
    "GET /api/observatory/saved-queries": (("GET /api/v1/queries/saved",), ""),
    "POST /api/observatory/saved-queries": (("POST /api/v1/queries/saved",), ""),
    "POST /api/observatory/schemas/diff": (
        ("GET /api/v1/assets/{asset_id}/schema-diff",),
        "Requires `env` and `from_run`; `to_run` is optional.",
    ),
    "GET /api/observatory/search": (
        ("GET /api/v1/search",),
        "Requires `env`. `kind` is a subset of `asset,run`.",
    ),
    "GET /api/observatory/services": (
        ("GET /api/v1/services",),
        "",
    ),
    "GET /api/observatory/services/{service_id}": ((), ""),
    "GET /api/observatory/settings": ((), ""),
    "GET /api/observatory/stage-diff": ((), ""),
    "GET /api/observatory/storage": ((), ""),
    "GET /api/observatory/surface-capabilities": ((), ""),
    "GET /api/observatory/table-preview/{table_id}": ((), ""),
    "GET /api/observatory/tables": ((), ""),
    "GET /api/observatory/workflow-wizard": ((), ""),
    "POST /api/observatory/workflow-wizard/actions": ((), ""),
    "POST /api/observatory/workflow-wizard/proposals": ((), ""),
}


def legacy_replacements(endpoints: list[dict[str, Any]]) -> list[dict[str, object]]:
    """Return the replacement row for every removed route, checked against the API."""
    routes = {f"{item['method']} {item['path']}" for item in endpoints}
    deprecated = {f"{item['method']} {item['path']}" for item in endpoints if item["deprecated"]}
    remaining = sorted(
        route for route in routes if route.split(" ", 1)[1].startswith("/api/observatory")
    )
    if remaining:
        raise RuntimeError(f"/api/observatory was removed in 0.20.0 but still serves {remaining}")
    rows = []
    for route, (replacements, note) in sorted(LEGACY_REPLACEMENTS.items(), key=_route_key):
        unknown = [item for item in replacements if item not in routes or item in deprecated]
        if unknown:
            raise RuntimeError(f"{route} names replacements that are not live v1 routes: {unknown}")
        rows.append({"route": route, "replacements": list(replacements), "note": note})
    return rows


def unversioned_replacements(endpoints: list[dict[str, Any]]) -> list[dict[str, object]]:
    """Return each removed unversioned route with the /api/v1 route that serves it now."""
    from phlo_api.legacy_routes import LEGACY_FAMILIES, MOVED_ROUTES, REMOVED_IN

    live = {f"{item['method']} {item['path']}" for item in endpoints}
    still_mounted = sorted(
        route
        for route in live
        if any(
            route.split(" ", 1)[1] == family.prefix
            or route.split(" ", 1)[1].startswith(family.prefix + "/")
            for family in LEGACY_FAMILIES
        )
    )
    if still_mounted:
        raise RuntimeError(
            f"Unversioned routes removed in {REMOVED_IN} are mounted: {still_mounted}"
        )
    rows = []

    def openapi_path(route: str) -> str:
        # Starlette converters (``{name:path}``) are not part of OpenAPI paths.
        return re.sub(r"\{(\w+):\w+\}", r"{\1}", route)

    moved = {
        openapi_path(route): openapi_path(successor) for route, successor in MOVED_ROUTES.items()
    }
    for route, successor in sorted(moved.items(), key=_route_key):
        if successor not in live:
            raise RuntimeError(f"{route} has no live successor {successor}")
        rows.append({"route": route, "replacement": successor, "removed_in": REMOVED_IN})
    moved_families = {
        family.prefix
        for family in LEGACY_FAMILIES
        for route in moved
        if route.split(" ", 1)[1].startswith(family.prefix)
    }
    if moved_families != {family.prefix for family in LEGACY_FAMILIES}:
        raise RuntimeError("Every unversioned route family must have moved routes")
    return rows


def _route_key(item: tuple[str, object]) -> tuple[str, str]:
    method, path = item[0].split(" ", 1)
    return path, method


def endpoint_description(operation: Mapping[str, Any]) -> str:
    """Return the first paragraph of an endpoint's docstring, or its name in plain words."""
    paragraph = operation.get("description", "").strip().split("\n\n", 1)[0]
    if paragraph:
        return " ".join(paragraph.replace("``", "`").split())
    return operation.get("summary", "").removeprefix("V1 ").capitalize()


def http_docs(root: Path) -> tuple[dict[str, object], str]:
    prepare_imports(root)
    try:
        from phlo_api.main import app

        schema = app.openapi()
    except Exception as exc:
        raise RuntimeError(f"Cannot load FastAPI OpenAPI from phlo_api.main: {exc}") from exc
    endpoints = []
    for path, operations in sorted(schema["paths"].items()):
        for method in METHODS:
            if method in operations:
                operation = operations[method]
                endpoints.append(
                    {
                        "method": method.upper(),
                        "path": path,
                        "summary": operation.get("summary", ""),
                        "description": endpoint_description(operation),
                        "tags": sorted(operation.get("tags", [])),
                        "operation_id": operation.get("operationId"),
                        "deprecated": bool(operation.get("deprecated")),
                    }
                )
    endpoints.sort(key=lambda item: (item["path"], item["method"]))
    replacements = legacy_replacements(endpoints)
    unversioned = unversioned_replacements(endpoints)
    data: dict[str, object] = {
        "schema_version": 1,
        "api": schema["info"],
        "endpoint_count": len(endpoints),
        "endpoints": endpoints,
        "legacy_replacements": replacements,
        "unversioned_replacements": unversioned,
    }
    lines = [
        "# HTTP API",
        "",
        "<!-- Generated by scripts/generate_reference_docs.py. Do not edit the endpoint inventory directly. -->",
        "",
        "The API is what Observatory, the MCP server and your own programs use. It listens on port 4000. A puddle does not run it until you add it with `uv run phlo services add phlo-api`.",
        "",
        "For example, this lists the tables:",
        "",
        "```bash",
        "curl 'http://localhost:4000/api/v1/tables?env=dev'",
        "```",
        "",
        "- Every address except `/health` starts with `/api/v1`.",
        "- `/health` answers anyone. The others ask who you are once sign-in is on: see [Tokens for agents and scripts](auth-and-access.md#tokens-for-agents-and-scripts).",
        "- Most need `env`, the name of an environment.",
        "- `http://localhost:4000/docs` shows the parameters and answers of each one, and lets you try it.",
        "- The API is alpha: it can still change between releases. The [stability policy](stability-policy.md) has the rules.",
        "",
        f"## Endpoints ({len(endpoints)})",
        "",
    ]
    areas: dict[str, list[dict[str, Any]]] = {}
    for item in endpoints:
        segments = item["path"].removeprefix("/api/v1/").strip("/").split("/")
        areas.setdefault(segments[0], []).append(item)
    for area, items in sorted(areas.items()):
        lines += [f"### {area}", "", "| Request | What it does |", "| --- | --- |"]
        lines += [
            f"| `{item['method']} {item['path']}` | {cell(item['description'])} |" for item in items
        ]
        lines.append("")
    lines += [
        "## Legacy route replacements",
        "",
        f"The {len(replacements)} `/api/observatory` addresses were removed in `0.20.0` ([ADR 0053](../architecture/decisions/0053-what-1-0-promises.md)). This lists what to use instead. `None` means that nothing used it, and nothing replaces it.",
        "",
        "| Removed route | Replacement | Notes |",
        "| --- | --- | --- |",
    ]
    for row in replacements:
        replacement = "<br>".join(f"`{item}`" for item in row["replacements"]) or "None"
        note = cell(row["note"]) if row["note"] else ""
        lines.append(f"| `{row['route']}` | {replacement} | {note} |")
    lines += [
        "",
        "## Unversioned route replacements",
        "",
        f"The other {len(unversioned)} addresses without `/v1` were also removed. Each one is now under `/api/v1`.",
        "",
        "| Removed route | Replacement | Removed in |",
        "| --- | --- | --- |",
    ]
    for row in unversioned:
        lines.append(f"| `{row['route']}` | `{row['replacement']}` | `{row['removed_in']}` |")
    return data, "\n".join(lines).rstrip() + "\n"


def support_docs(root: Path) -> tuple[dict[str, object], str]:
    manifest = json.loads((root / "registry/support/v1.json").read_text(encoding="utf-8"))
    gate_map = {item["name"]: item for item in manifest["gates"]["components"]}
    components = []
    for plural, singular in (
        ("packages", "package"),
        ("services", "service"),
        ("capabilities", "capability"),
    ):
        for item in manifest[plural]:
            name = f"{singular}:{item['name']}"
            gate = gate_map.get(name, {})
            components.append(
                {
                    "component": name,
                    "target_profile": item.get("scope", "not specified"),
                    "target_status": item.get("target_status", "not specified"),
                    "current_maturity": item.get(
                        "current_maturity", manifest["current_release"]["maturity"]
                    ),
                    "readiness": gate.get("status", "not gated"),
                    "applicable_gates": gate.get("applicable_gates", []),
                    "blockers": gate.get("blocked_by", []),
                }
            )
    components.sort(key=lambda item: item["component"])
    data: dict[str, object] = {
        "schema_version": 1,
        "release": manifest["current_release"],
        "gate_status": manifest["gates"]["status"],
        "component_count": len(components),
        "components": components,
    }
    release = manifest["current_release"]
    lines = [
        "# Support matrix",
        "",
        "<!-- Generated from registry/support/v1.json by scripts/generate_reference_docs.py. Do not edit this page directly. -->",
        "",
        f"Release `{release['version']}` has `{release['maturity']}` maturity. Production readiness is `{str(release['production_ready']).lower()}`.",
        "",
        "This page is for people who prepare a release. To see which packages you can rely on, read [Package support](package-support.md).",
        "",
        "A target profile states the intended support boundary. Maturity and readiness state what is available now. Gates and blockers state what must pass before release.",
        "",
        "## Compatibility surface inventory",
        "",
        "`generated/compatibility-surface.json` is the checked inventory that the [ADR 0053](../architecture/decisions/0053-what-1-0-promises.md) decision 7 exit criteria require for the `blessed_core` profile: CLI command paths and parameters from `blessed_core` packages, `/api/v1` methods and paths plus `/health`, `phlo.__all__`, the covered entry-point groups and the entry points that `blessed_core` packages declare in them, hook event types and the envelope version, and the configuration and run-evidence schema versions. It excludes surfaces that decision 2 does not cover, such as legacy HTTP families, non-`blessed_core` packages, and underscore-prefixed names.",
        "",
        "The file does not record every covered detail. HTTP schemas, status codes and authorisation actions, the CLI JSON envelope and exit status, plugin base classes, capability specifications, `service.yaml`, project layout, and the support manifest shape remain governed by their decision 2 sources of truth, so an unchanged inventory does not show that those are unchanged.",
        "",
        "Run `make docs-reference-generate` to regenerate it with the other references. `make docs-reference-check`, which `make check` and the CI Python lane run, fails when the file is stale. Review a diff to this file as a change to a covered surface under ADR 0053 decision 4; during the decision 6 feature freeze, an addition also needs the recorded exception that decision 6 requires.",
        "",
        "## Release claims",
        "",
        f"- Release maturity: `{release['maturity']}`. The schema permits `alpha` and `supported`. `supported` is permitted only together with production readiness `true`. In a production-ready release, `blessed_core` components with target status `supported` may also report current maturity `supported`.",
        f"- Production readiness: `{str(release['production_ready']).lower()}`. `true` is permitted only when every required gate (`security`, `run_evidence`, `maintenance`, `upgrade_restore`, `golden_path`) is `passed` and every `blessed_core` gate component is `passed` or `not_required` (ADR 0053). A gate component is `not_required` only when no gate applies to it, and it still needs checked evidence.",
        f"- Production status: `{manifest['production']['status']}`. It is `blocked` until those gates pass, then `required_before_release` while production readiness is `false`, and `passed` once production readiness is `true`.",
        f"- Artifact pinning: `{manifest['artifact_pinning']}`. The schema permits `not_yet_published` and `published`; `published` records that the release set's artifacts are published and pinned by the release BOM (ADR 0050).",
        "- Release version: a `current_release.version` at or above `1.0.0` is rejected unless production readiness is `true`. Following PEP 440 ordering, pre-releases and dev releases of 1.0.0, such as `1.0.0rc1`, sort below `1.0.0` and are permitted. `1.0.0.post1` and pre-releases of later versions, such as `1.1.0rc1`, are not.",
        "",
    ]
    for prefix, heading in (
        ("capability:", "Capabilities"),
        ("package:", "Packages"),
        ("service:", "Services"),
    ):
        lines += [f"## {heading}", ""]
        for item in (entry for entry in components if entry["component"].startswith(prefix)):
            name = item["component"].removeprefix(prefix)
            gates = ", ".join(f"`{gate}`" for gate in item["applicable_gates"]) or "none"
            blockers = ", ".join(f"`{blocker}`" for blocker in item["blockers"]) or "none"
            lines += [
                f"### `{name}`",
                "",
                f"- Target profile: `{item['target_profile']}`; target status: `{item['target_status']}`.",
                f"- Current maturity: `{item['current_maturity']}`; readiness: `{item['readiness']}`.",
                f"- Applicable gates: {gates}.",
                f"- Blockers: {blockers}.",
                "",
            ]
    return data, "\n".join(lines).rstrip() + "\n"


PACKAGE_STATUSES = (
    (
        "supported",
        "Supported",
        "phlo intends to keep these working across 1.x releases. The release gates, golden path, "
        "and upgrade checks cover them. While phlo is alpha they can still change before 1.0.",
    ),
    (
        "preview",
        "Preview",
        "These work and have tests, but sit outside the v1 guarantee. Their behaviour, settings, "
        "or services can change in any release, and the release gates do not cover them.",
    ),
    (
        "development_only",
        "Development only",
        "These are for local development, examples, and tests. Do not deploy them.",
    ),
)
PACKAGE_SCOPES = {
    "blessed_core": "core",
    "optional": "optional",
    "outside_v1": "outside v1",
}

# How a package's stacks read when they are none, or all three.
COMES_WITH = {0: "none", 3: "every stack"}


def _project_stacks() -> Mapping[str, Any]:
    """phlo's stacks, read from their file: the release tool runs this without phlo installed."""
    # The builders are also given roots that hold only the files they document.
    path = Path(__file__).resolve().parents[1] / "src/phlo/cli/templates/stacks.py"
    spec = importlib.util.spec_from_file_location("_phlo_project_stacks", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot read the project stacks from {path}")
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look their module up while it is being made.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.STACKS


def package_support_docs(root: Path) -> tuple[dict[str, object], str]:
    """Project the support manifest into a per-package status table for users."""
    stacks = _project_stacks()
    manifest = json.loads((root / "registry/support/v1.json").read_text(encoding="utf-8"))
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    extras = pyproject["project"].get("optional-dependencies", {})

    def requirement_names(requirements: Sequence[str]) -> set[str]:
        return {re.split(r"[\s\[<>=!~;]", item, maxsplit=1)[0] for item in requirements}

    # What `phlo init` installs on each stack: its extra, that of the orchestrator it
    # starts with, and phlo-transform's. A stack that starts with dbt has it in its own.
    installs = {
        stack.name: {"phlo"}.union(
            *(
                requirement_names(extras.get(extra, []))
                for extra in (
                    stack.name,
                    stack.orchestrator,
                    *(["transform"] if stack.transform == "phlo-transform" else []),
                )
            )
        )
        for stack in stacks.values()
    }
    versions = {item["name"]: item["version"] for item in manifest["release_set"]["packages"]}
    descriptions: dict[str, str] = {"phlo": "Core CLI, configuration, capabilities, and runtime"}
    for path in sorted((root / "packages").glob("*/pyproject.toml")):
        project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
        descriptions[project["name"]] = project.get("description", "")
    known = {status for status, _, _ in PACKAGE_STATUSES}
    packages = []
    for item in manifest["packages"]:
        status = item["target_status"]
        if status not in known:
            raise ValueError(f"{item['name']}: unknown package target status {status!r}")
        packages.append(
            {
                "name": item["name"],
                "status": status,
                "scope": item["scope"],
                "current_maturity": item["current_maturity"],
                "version": versions.get(item["name"]),
                "stacks": [
                    name for name, installed in installs.items() if item["name"] in installed
                ],
                "description": descriptions.get(item["name"], ""),
            }
        )
    packages.sort(key=lambda entry: (not entry["stacks"], entry["name"]))
    release = manifest["current_release"]
    data: dict[str, object] = {
        "schema_version": 1,
        "release": release,
        "package_count": len(packages),
        "packages": packages,
    }
    lines = [
        "# Package support",
        "",
        "<!-- Generated from registry/support/v1.json by scripts/generate_reference_docs.py. Do not edit this page directly. -->",
        "",
        "Every `phlo-*` package has one of three support statuses. Use this page to decide which packages to rely on.",
        "",
        f"phlo `{release['version']}` is `{release['maturity']}` and production readiness is "
        f"`{str(release['production_ready']).lower()}`, so a supported package is the v1 target, not yet a 1.0 promise. "
        "The [support matrix](support-matrix.md) has the gates and blockers behind each status, and the "
        "[package reference](packages.md) explains what each package does and how to enable it.",
        "",
        "**Comes with** names the [stacks](../guides/choose-your-stack.md) whose new projects have the package. "
        "**Part of** is the v1 scope: `core` packages are in the v1 core profile, `optional` packages are opt-in, "
        "and `outside v1` packages are not part of the v1 boundary. **Version** is the version in the current release set.",
        "",
        "| Status | Packages |",
        "| --- | --- |",
    ]
    for status, heading, _ in PACKAGE_STATUSES:
        count = sum(1 for entry in packages if entry["status"] == status)
        anchor = heading.lower().replace(" ", "-")
        lines.append(f"| [{heading}](#{anchor}) | {count} |")
    lines.append("")
    for status, heading, meaning in PACKAGE_STATUSES:
        lines += [
            f"## {heading}",
            "",
            meaning,
            "",
            "| Package | What it provides | Comes with | Part of | Version |",
            "| --- | --- | --- | --- | --- |",
        ]
        for entry in (entry for entry in packages if entry["status"] == status):
            lines.append(
                f"| `{entry['name']}` | {cell(entry['description'])} | "
                f"{COMES_WITH.get(len(entry['stacks'])) or ', '.join(entry['stacks'])} | "
                f"{PACKAGE_SCOPES.get(entry['scope'], entry['scope'])} | "
                f"{cell(entry['version'] or 'unreleased')} |"
            )
        lines.append("")
    return data, "\n".join(lines).rstrip() + "\n"


def topology_docs(root: Path) -> tuple[dict[str, object], str]:
    """Project the existing typed service definitions, including package companions."""
    prepare_imports(root)
    from phlo.plugins._service_yaml import load_service_yaml
    from phlo.plugins.discovery._service_definition import ServiceDefinition
    from phlo.plugins.discovery._service_dependency_resolution import resolve_service_dependencies

    definitions = {}
    services = []
    for path in sorted((root / "packages").glob("*/src/*/*.yaml")):
        manifest = load_service_yaml(path)
        if "name" not in manifest or "compose" not in manifest:
            continue
        definition = ServiceDefinition.from_dict(manifest, path.parent)
        if definition.name in definitions:
            raise ValueError(f"Duplicate service identity: {definition.name}")
        definition.validate_port_defaults()
        definitions[definition.name] = definition
        services.append(
            {
                "name": definition.name,
                "source": path.relative_to(root).as_posix(),
                "package": path.parts[-4],
                "profile": definition.profile,
                # As declared: an orchestrator's services are defaults only on that orchestrator.
                "default": bool(manifest.get("default", False)),
                "depends_on": sorted(definition.depends_on),
                "requires": sorted(definition.requires),
                "provides": sorted(definition.provides),
                "ports": [asdict(port) for port in definition.ports],
            }
        )
    provided = {role for definition in definitions.values() for role in definition.provides}
    for definition in definitions.values():
        missing = set(definition.depends_on) - definitions.keys()
        if missing:
            raise ValueError(f"{definition.name}: unknown service dependencies: {sorted(missing)}")
        unprovided = set(definition.requires) - provided
        if unprovided:
            raise ValueError(f"{definition.name}: no service provides {sorted(unprovided)}")
    resolve_service_dependencies(list(definitions.values()))
    services.sort(key=lambda item: item["name"])
    data: dict[str, object] = {"schema_version": 1, "services": services}
    lines = [
        "# Services and ports",
        "",
        "<!-- Generated from package service manifests by scripts/generate_reference_docs.py. Do not edit directly. -->",
        "",
        "Every service that a phlo package can add to your stack, and the port to open on your computer. Your project runs only the ones it uses: `uv run phlo services status` lists them.",
        "",
        "To use another port, set the variable in brackets, for example `DAGSTER_PORT: 10106` under [`env` in `phlo.yaml`](configuration.md#env), and run `uv run phlo services init` again.",
        "",
        "- **Starts after** lists what must run first. A name in *italics* is a job and not a service: whichever service in your stack does it.",
        "- **Does the job** is what other services can use it for.",
        "- **Added by** is `default` if `phlo services init` adds the service once its package is installed. Otherwise it is the profile, or `name`, to give to `phlo services add`.",
        "",
        "[How services are connected](../architecture/service-topology.md) explains the design.",
        "",
        "| Service | Port on your computer | Starts after | Does the job | Added by | Package |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for service in services:
        ports = "<br>".join(
            f"{port['host_port']}" + (f" (`{port['env_var']}`)" if port["env_var"] else "")
            for port in service["ports"]
        )
        after = ", ".join(
            [f"`{name}`" for name in service["depends_on"]]
            + [f"*{name}*" for name in service["requires"]]
        )
        provides = ", ".join(f"*{name}*" for name in service["provides"])
        added_by = "default" if service["default"] else f"`{service['profile'] or 'name'}`"
        lines.append(
            f"| `{service['name']}` | {ports or 'None'} | {after or 'Nothing'} | {provides} | {added_by} | [{service['package']}](../../{service['source']}) |"
        )
    return data, "\n".join(lines) + "\n"


def compatibility_surface(
    root: Path, cli: Mapping[str, Any], http: Mapping[str, Any]
) -> dict[str, object]:
    """Project the ADR 0053 decision 2 surface of the blessed_core profile."""
    prepare_imports(root)
    import phlo
    from phlo.hooks import events
    from phlo.plugins.base import PLUGIN_API_VERSION
    from phlo.plugins.discovery import PLUGIN_FAMILIES

    manifest = json.loads((root / "registry/support/v1.json").read_text(encoding="utf-8"))
    packages = sorted(
        item.removeprefix("package:")
        for item in manifest["profiles"]["blessed_core"]["components"]
        if item.startswith("package:")
    )
    commands = [
        {
            "command": command["command"],
            "package": command["package"],
            "parameters": [
                {key: value for key, value in parameter.items() if key != "help"}
                for parameter in command["parameters"]
            ],
        }
        for command in cli["commands"]
        if command["package"] in packages
    ]
    routes = [
        f"{item['method']} {item['path']}"
        for item in http["endpoints"]
        if item["path"] == "/health" or item["path"].startswith("/api/v1/")
    ]
    groups = sorted(
        {family.entry_point_group for family in PLUGIN_FAMILIES.values()}
        | {"phlo.plugins.observatory", "phlo.project_templates"}
    )
    entry_points: dict[str, list[str]] = {group: [] for group in groups}
    for package in packages:
        for entry_point in distribution(package).entry_points:
            if entry_point.group in entry_points:
                entry_points[entry_point.group].append(
                    f"{package}: {entry_point.name} = {entry_point.value}"
                )
    event_types = sorted(
        name
        for name, value in vars(events).items()
        if isinstance(value, type)
        and issubclass(value, events.HookEvent)
        and value is not events.HookEvent
    )
    python_api = sorted(name for name in phlo.__all__ if not name.startswith("_"))
    schemas = manifest["release_set"]["schemas"]
    return {
        "schema_version": 1,
        "profile": "blessed_core",
        "packages": packages,
        "counts": {
            "cli_commands": len(commands),
            "http_routes": len(routes),
            "python_api_names": len(python_api),
            "entry_point_groups": len(groups),
            "entry_points": sum(map(len, entry_points.values())),
            "hook_event_types": len(event_types),
        },
        "cli": commands,
        "http": routes,
        "python_api": python_api,
        "entry_points": {group: sorted(items) for group, items in entry_points.items()},
        "hook_events": {
            "envelope_version": events.EVENT_VERSION,
            "types": event_types,
        },
        "schemas": {name: schemas[name]["version"] for name in ("configuration", "database")},
        "plugin_api": PLUGIN_API_VERSION,
    }


def render_json(data: object) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# The groups of phlo.helpers, in the order of the page. Each module needs a title here.
HELPER_GROUPS: tuple[tuple[str, str], ...] = (
    ("io", "Read tables"),
    ("partitions", "Work with days"),
    ("incremental", "Load only what is new"),
    ("ingestion", "Shape records before a load"),
    ("tables", "Write tables"),
    ("sql", "Write SQL safely"),
    ("schema", "Describe columns"),
    ("reconciliation", "Compare two sides"),
    ("quality", "Describe checks"),
    ("references", "Check against a reference table"),
    ("effective", "Look up what was valid on a date"),
    ("bitemporal", "Ask what was known at a time"),
    ("supersession", "Follow corrections"),
    ("events", "Work with events"),
    ("states", "Check the order of states"),
    ("crosswalks", "Match ids between systems"),
    ("errors", "Handle errors"),
    ("observability", "Log, measure and alert"),
    ("lineage", "Record what was read and written"),
    ("evidence", "Sum up a run"),
    ("publishing", "Publish tables"),
    ("governance", "Mask and check access"),
    ("wap", "Write, audit, publish in code"),
    ("backfills", "Plan a load of past days"),
    ("maintenance", "Look after tables"),
    ("storage", "Name places in a bucket"),
    ("artifacts", "List files with their checksums"),
    ("connections", "Turn addresses into connections"),
    ("testing", "Test without a stack"),
)


def _call(name: str, function: Any) -> str:
    """Show how to call ``function``, without its type annotations."""
    signature = inspect.signature(function)
    parameters = [
        item.replace(annotation=inspect.Parameter.empty)
        for item in signature.parameters.values()
        # Only for code that brings its own engine or runs inside a provider.
        if item.name not in {"query_engine", "runtime"}
    ]
    text = str(signature.replace(parameters=parameters, return_annotation=inspect.Signature.empty))
    # The address of a default object would change the page on every run.
    return name + re.sub(r"<([\w. ]+?) (?:object )?at 0x[0-9a-f]+>", r"\1", text)


def helpers_docs(root: Path) -> tuple[dict[str, object], str]:
    """List the public functions and classes of ``phlo.helpers``."""
    prepare_imports(root)
    package = importlib.import_module("phlo.helpers")
    groups: dict[str, list[dict[str, str]]] = {}
    for name in sorted(package.__all__, key=str.lower):
        value = getattr(package, name)
        summary = (inspect.getdoc(value) or "").split("\n\n")[0].replace("\n", " ").strip()
        summary = summary.replace("``", "`")
        if not summary:
            raise ValueError(f"phlo.helpers.{name} has no docstring")
        groups.setdefault(value.__module__.removeprefix("phlo.helpers."), []).append(
            {
                "name": name,
                "kind": "class" if inspect.isclass(value) else "function",
                "call": _call(name, value),
                "summary": _sentence(summary),
            }
        )
    titles = dict(HELPER_GROUPS)
    if set(titles) != set(groups):
        raise ValueError(f"HELPER_GROUPS does not match: {sorted(set(titles) ^ set(groups))}")
    lines = [
        "# Helper functions",
        "",
        "<!-- Generated from src/phlo/helpers by scripts/generate_reference_docs.py. Do not edit this page directly. -->",
        "",
        "Small functions for the code in your pipelines, so that you do not have to write them yourself. "
        "All of them come from one place:",
        "",
        "```python",
        "from phlo.helpers import query_scalar, reconcile_counts",
        "",
        'loaded = query_scalar("SELECT count(*) FROM raw.orders")',
        "result = reconcile_counts(1200, loaded, tolerance=5)",
        "print(result.passed)",
        "```",
        "",
        "They work with the query engine and the table store that the project uses. You need none of them: "
        "a load, a model or a check does its job without. The [Python API](python-api.md) has the decorators.",
        "",
        "A function that reads or writes also takes `query_engine`, `table_store` or `runtime`. Leave them out, "
        "and phlo uses what the project has chosen.",
        "",
        "`read_table` and `read_partition` stop after 1,000 rows. Give `limit=None` for all of them.",
    ]
    for module, title in HELPER_GROUPS:
        lines += ["", f"## {title}", ""]
        for item in sorted(groups[module], key=lambda entry: entry["kind"] == "class"):
            lines.append(f"- `{item['call']}`: {item['summary']}")
    data: dict[str, object] = {
        "schema_version": 1,
        "helper_count": sum(len(items) for items in groups.values()),
        "groups": [
            {"module": f"phlo.helpers.{module}", "title": title, "helpers": groups[module]}
            for module, title in HELPER_GROUPS
        ],
    }
    return data, "\n".join(lines) + "\n"


_PARALLEL_BUILDERS = frozenset({"cli", "settings", "http-api"})


def _run_named_builder(args: tuple[str, Path]) -> tuple[str, dict[str, object], str]:
    name, root = args
    builder = {
        "cli": cli_docs,
        "settings": settings_docs,
        "http-api": http_docs,
    }[name]
    data, markdown = builder(root)
    return name, data, markdown


def outputs(root: Path) -> dict[Path, str]:
    destination = root / "docs/reference"
    result = {}
    built = {}
    builders: tuple[tuple[str, Callable[[Path], tuple[dict[str, object], str]]], ...] = (
        ("cli", cli_docs),
        ("settings", settings_docs),
        ("http-api", http_docs),
        ("support-matrix", support_docs),
        ("package-support", package_support_docs),
        ("service-topology", topology_docs),
        ("helpers", helpers_docs),
    )
    # Run the three heavy import-bound builders concurrently only when invoked as a real
    # script (not monkeypatched in unit tests) so ProcessPoolExecutor stays picklable.
    can_parallel = (
        __name__ == "__main__"
        and cli_docs.__module__ == __name__
        and settings_docs.__module__ == __name__
        and http_docs.__module__ == __name__
    )
    if can_parallel:
        with ProcessPoolExecutor(max_workers=3) as pool:
            for name, data, markdown in pool.map(
                _run_named_builder, [("http-api", root), ("cli", root), ("settings", root)]
            ):
                built[name] = data
                result[destination / f"{name}.md"] = markdown
                result[destination / "generated" / f"{name}.json"] = render_json(data)
    for name, builder in builders:
        if name in built:
            continue
        data, markdown = builder(root)
        built[name] = data
        result[destination / f"{name}.md"] = markdown
        result[destination / "generated" / f"{name}.json"] = render_json(data)
    result[destination / "generated" / "compatibility-surface.json"] = render_json(
        compatibility_surface(root, built["cli"], built["http-api"])
    )
    return result


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent, text=True)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_outputs(rendered: Mapping[Path, str], *, check: bool) -> list[Path]:
    changed = [
        path
        for path, content in rendered.items()
        if not path.exists() or path.read_text(encoding="utf-8") != content
    ]
    if not check:
        for path in changed:
            atomic_write(path, rendered[path])
    return changed


_REF_CACHE_PATH = ROOT / ".import_linter_cache/ref_docs_v1.json"


def _reference_fingerprint(root: Path) -> str:
    """Hash mtime_ns and size of every source, manifest, script, and output file."""
    hasher = hashlib.blake2b(digest_size=16)
    tracked: list[Path] = [
        root / "pyproject.toml",
        root / "registry/support/v1.json",
        root / "scripts/generate_reference_docs.py",
        *sorted((root / "packages").glob("*/pyproject.toml")),
        *sorted((root / "packages").glob("*/src/*/*.yaml")),
        *sorted((root / "docs/reference").glob("*.md")),
        *sorted((root / "docs/reference/generated").glob("*.json")),
    ]
    for source in roots(root):
        if source.is_dir():
            for current, dirs, files in os.walk(source):
                dirs[:] = sorted(
                    d for d in dirs if d not in {"__pycache__", "node_modules", "dist"}
                )
                for filename in sorted(files):
                    if filename.endswith(".py"):
                        tracked.append(Path(current) / filename)
    for path in tracked:
        try:
            st = path.stat()
        except OSError:
            continue
        hasher.update(f"{path}:{st.st_mtime_ns}:{st.st_size}\n".encode())
    return hasher.hexdigest()


def _cache_matches(root: Path, fingerprint: str) -> bool:
    try:
        data = json.loads(_REF_CACHE_PATH.read_text(encoding="utf-8"))
        return data.get("root") == str(root) and data.get("fingerprint") == fingerprint
    except (OSError, json.JSONDecodeError):
        return False


def _write_cache(root: Path, fingerprint: str) -> None:
    try:
        _REF_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _REF_CACHE_PATH.write_text(
            json.dumps({"root": str(root), "fingerprint": fingerprint}), encoding="utf-8"
        )
    except OSError:
        pass


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Report stale generated files without writing them."
    )
    parser.add_argument(
        "--no-cache", action="store_true", help="Bypass the local mtime+size check cache."
    )
    args = parser.parse_args(argv)
    use_cache = (
        args.check and not args.no_cache and not os.environ.get("CI") and __name__ == "__main__"
    )
    fingerprint = _reference_fingerprint(ROOT) if use_cache else ""
    if use_cache and _cache_matches(ROOT, fingerprint):
        print("Reference documentation already current: 0 file(s) (cached).")
        return 0
    try:
        changed = write_outputs(outputs(ROOT), check=args.check)
    except Exception as exc:
        parser.exit(1, f"reference generation failed: {exc}\n")
    if args.check and changed:
        paths = "\n".join(f"  {path.relative_to(ROOT)}" for path in changed)
        parser.exit(
            1,
            f"generated reference documentation is stale:\n{paths}\nRun: python scripts/generate_reference_docs.py\n",
        )
    if use_cache and not changed:
        _write_cache(ROOT, fingerprint)
    print(
        f"Reference documentation {'updated' if changed else 'already current'}: {len(changed)} file(s)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
