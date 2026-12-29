"""Render `.env` and `.env.local` content from discovered service definitions.

Non-secret defaults go to `.env`; secrets and local overrides go to
`.env.local` with freshly generated secret material for new variables.
Values are normalized to strings (None becomes empty, bools become
true/false, lists and mappings JSON) before rendering.
"""

import base64
import json
import re
import secrets
from collections.abc import Mapping
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from phlo.config.dotenv import parse_dotenv, value_of
from phlo.plugins.discovery.services import ServiceDefinition


def _default_package_version(package: str) -> str:
    """Return the installed package version for repeatable service image builds."""
    try:
        return version(package)
    except PackageNotFoundError:
        return ""


def normalize_env_value(value: Any) -> str:
    """Serialize a value for `.env` output; None becomes empty, bools, lists and mappings JSON."""
    if value is None:
        return ""
    if isinstance(value, bool | list | dict):
        return json.dumps(value, default=str)
    return str(value)


def _setting_text(value: str) -> str:
    """What to write after ``NAME=`` for a value of ``env:``.

    Quoted only where a reader of the file would cut or change it. Compose still fills in
    ``${NAME}``, as it does without quotes.
    """
    if value_of(value) == value and value == value.strip():
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def normalize_env_overrides(env_overrides: dict[str, Any]) -> dict[str, str]:
    """Normalize project overrides into a new string-keyed, string-valued mapping."""
    normalized: dict[str, str] = {}
    for key, value in env_overrides.items():
        if not isinstance(key, str):
            continue
        normalized[key] = normalize_env_value(value)
    return normalized


def update_env_settings(
    text: str, settings: Mapping[str, Any], compose_text: str = ""
) -> tuple[str, list[str]]:
    """Bring the settings of a generated `.env` up to date without rendering it again.

    A setting that the file does not have is added when ``compose_text`` uses it. Returns
    the new text and the names of the settings that changed.
    """
    present = parse_dotenv(text)
    changed: dict[str, str] = {}
    for name, value in normalize_env_overrides(dict(settings)).items():
        used = name in present or re.search(rf"\$\{{?{re.escape(name)}\b", compose_text)
        written = _setting_text(value)
        if used and present.get(name) != value_of(written):
            changed[name] = written
    if not changed:
        return text, []
    left = dict(changed)
    lines = []
    for line in text.splitlines():
        name = next(iter(parse_dotenv(line)), None)
        if name in changed:
            left.pop(name, None)
            line = f"{name}={changed[name]}"
        lines.append(line)
    lines.extend(f"{name}={written}" for name, written in left.items())
    return "\n".join(lines) + "\n", sorted(changed)


_SECRET_FORMAT_TOKEN = re.compile(r"\{(base64|hex):(\d+)\}")


def _formatted_secret(template: str) -> str:
    """Fill ``{base64:N}`` and ``{hex:N}`` with N fresh random bytes."""

    def fill(match: re.Match[str]) -> str:
        data = secrets.token_bytes(int(match.group(2)))
        return base64.b64encode(data).decode("ascii") if match.group(1) == "base64" else data.hex()

    if not _SECRET_FORMAT_TOKEN.search(template):
        raise ValueError(f"Secret format {template!r} has no {{base64:N}} or {{hex:N}} part")
    return _SECRET_FORMAT_TOKEN.sub(fill, template)


def generate_local_secret(
    var_name: str | None = None, var_config: Mapping[str, Any] | None = None
) -> str:
    """Generate local secret material for newly rendered `.env.local` files.

    A service declares a value its image needs in a set shape with
    ``generate: {format: "name:{base64:32}"}`` on the variable.
    """
    generate = (var_config or {}).get("generate")
    if isinstance(generate, Mapping) and generate.get("format"):
        return _formatted_secret(str(generate["format"]))
    if var_name and var_name.upper() == "OAUTH2_PROXY_COOKIE_SECRET":
        # oauth2-proxy requires a 16, 24 or 32 byte AES key.
        return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    if var_name and var_name.upper() == "OPENMETADATA_PASSWORD":
        # OpenMetadata requires 8-56 characters with upper and lower case
        # letters, a digit and a special character.
        return f"Phlo1!{secrets.token_urlsafe(24)}"
    if var_name and var_name.upper() == "PHLO_PII_HASH_KEY":
        # HMAC key for opt-in PII hashing at ingest: 256 bits, hex.
        return secrets.token_hex(32)
    if var_name and var_name.upper() == "POLARIS_ROOT_CREDENTIALS":
        return f"root:{secrets.token_urlsafe(32)}"
    if var_name and var_name.upper() in {
        "MINIO_ROOT_PASSWORD",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SECRET_KEY",
        "S3_SECRET_KEY",
        "S3_SECRET_ACCESS_KEY",
        "ICEBERG_S3_SECRET_KEY",
        "DAGSTER_MINIO_SECRET_KEY",
    }:
        return secrets.token_hex(20)
    return f"phlo_{secrets.token_urlsafe(32)}"


def render_env(
    services: list[ServiceDefinition],
    *,
    env_overrides: dict[str, Any] | None,
    include_secrets: bool,
    include_non_secrets: bool,
    existing_values: dict[str, str] | None,
    header_lines: list[str],
) -> str:
    """Render environment file content for selected service variables."""
    lines = list(header_lines)

    overrides = normalize_env_overrides(env_overrides or {})
    existing_values = existing_values or {}

    categories, seen_vars = _group_env_vars(services)
    _append_env_sections(
        lines, categories, overrides, existing_values, include_secrets, include_non_secrets
    )
    if include_non_secrets:
        extra_overrides = {k: v for k, v in overrides.items() if k not in seen_vars}
        if extra_overrides:
            lines.append("# Project Overrides")
            for key in sorted(extra_overrides):
                lines.append(f"{key}={_setting_text(extra_overrides[key])}")
            lines.append("")

    if include_secrets:
        secret_vars = {
            var_name
            for service in services
            for var_name, var_config in service.env_vars.items()
            if bool(var_config.get("secret", False))
        }
        extra_existing = {
            k: v for k, v in existing_values.items() if k not in seen_vars and k not in secret_vars
        }
        if extra_existing:
            lines.append("# Local Overrides")
            for key in sorted(extra_existing):
                lines.append(f"{key}={extra_existing[key]}")
            lines.append("")

    return "\n".join(lines)


def _group_env_vars(
    services: list[ServiceDefinition],
) -> tuple[dict[str, list[tuple[str, dict[str, Any]]]], set[str]]:
    categories: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    seen_vars: set[str] = set()

    for service in services:
        category = service.category
        if category not in categories:
            categories[category] = []

        for var_name, var_config in service.env_vars.items():
            if var_name in seen_vars:
                continue
            seen_vars.add(var_name)
            categories[category].append((var_name, var_config))
    return categories, seen_vars


def _append_env_sections(
    lines: list[str],
    categories: dict[str, list[tuple[str, dict[str, Any]]]],
    overrides: dict[str, str],
    existing_values: dict[str, str],
    include_secrets: bool,
    include_non_secrets: bool,
) -> None:
    category_titles = {
        "core": "Core Infrastructure",
        "orchestration": "Orchestration",
        "bi": "Business Intelligence",
        "admin": "Admin Tools",
        "api": "API Layer",
        "observability": "Observability",
    }

    for category, vars_list in categories.items():
        if not vars_list:
            continue

        section_lines: list[str] = []
        title = category_titles.get(category, category.title())
        section_lines.append(f"# {title}")
        for var_name, var_config in vars_list:
            is_secret = bool(var_config.get("secret", False))
            if is_secret and not include_secrets:
                continue
            if not is_secret and not include_non_secrets:
                continue
            section_lines.extend(
                _render_env_variable(var_name, var_config, overrides, existing_values, is_secret)
            )

        if len(section_lines) > 1:
            lines.extend(section_lines)
            lines.append("")


def _render_env_variable(
    var_name: str,
    var_config: dict[str, Any],
    overrides: dict[str, str],
    existing_values: dict[str, str],
    is_secret: bool,
) -> list[str]:
    default = var_config.get("default", "")
    package_name = var_config.get("package")
    if package_name and not default:
        default = _default_package_version(str(package_name))
    elif var_name == "PHLO_VERSION" and not default:
        default = _default_package_version("phlo")
    value = (
        _setting_text(overrides[var_name])
        if var_name in overrides
        else normalize_env_value(default)
    )
    if is_secret and var_name in existing_values:
        value = existing_values[var_name]
    elif is_secret and var_name not in overrides and var_config.get("generate", True) is not False:
        # `generate: false` marks a credential issued elsewhere (an identity
        # provider, a Git host): a random value could never work, so it stays empty.
        value = generate_local_secret(var_name, var_config)
    lines = []
    if description := var_config.get("description", ""):
        lines.append(f"# {description}")
    lines.append(f"{var_name}={value}")
    return lines


def generate_env(
    services: list[ServiceDefinition],
    env_overrides: dict[str, Any] | None = None,
) -> str:
    """Render non-secret defaults into `.env` content."""
    return render_env(
        services,
        env_overrides=env_overrides,
        include_secrets=False,
        include_non_secrets=True,
        existing_values=None,
        header_lines=[
            "# Settings of the project's services",
            "# Generated by: phlo services init",
            "# Non-secret defaults; override in phlo.yaml (env:) or with `phlo secrets set`",
            "",
        ],
    )


def generate_env_local(
    services: list[ServiceDefinition],
    env_overrides: dict[str, Any] | None = None,
    existing_values: dict[str, str] | None = None,
) -> str:
    """Render secrets and local overrides into `.env.local` content, preserving existing values."""
    return render_env(
        services,
        env_overrides=env_overrides,
        include_secrets=True,
        include_non_secrets=False,
        existing_values=existing_values,
        header_lines=[
            "# phlo Local Secrets",
            "# Generated by: phlo services init",
            "# Safe to edit; values are preserved on regeneration",
            "",
        ],
    )


def missing_generated_secrets(
    services: list[ServiceDefinition],
    existing_values: Mapping[str, str],
) -> dict[str, str]:
    """Generate the secrets the services declare that the project does not have yet.

    A release can add a credential that an existing project's secrets file
    predates. A value in ``existing_values`` (the project's env files and the
    process environment) is kept; a credential issued elsewhere (``generate: false``) is never invented.
    """
    generated: dict[str, str] = {}
    for service in services:
        for var_name, var_config in service.env_vars.items():
            if not isinstance(var_config, dict) or not var_config.get("secret", False):
                continue
            if var_config.get("generate", True) is False or var_name in generated:
                continue
            if existing_values.get(var_name):
                continue
            generated[var_name] = generate_local_secret(var_name, var_config)
    return generated


_OFF_VALUES = frozenset({"", "off", "false", "0", "no"})


def unsupported_env_settings(
    services: list[ServiceDefinition], env: Mapping[str, object]
) -> list[str]:
    """Explain each setting in ``env`` that a selected service declares it does not apply.

    A value that is empty or an off switch (``off``, ``false``, ``0``, ``no``)
    asks for nothing and is allowed.
    """
    problems: list[str] = []
    for service in services:
        for name, instead in sorted((service.unsupported_env or {}).items()):
            value = str(env.get(name) or "").strip().strip("'\"")
            if value.lower() not in _OFF_VALUES:
                problems.append(f"{name} is set but {service.name} does not apply it: {instead}")
    return problems
