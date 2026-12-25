"""The phlo.yaml a new project starts with."""

from __future__ import annotations

import json

from phlo.yaml_writer import yaml_line

PHLO_CONFIG_TEMPLATE = """# Phlo Project Configuration
# The phlo.yaml format; `phlo migrate config` rewrites older formats.
format_version: 2
name: {name}
description: {description}

# This file can include others, such as one for alerts:
#
# include:
#   - config/*.yaml

# Configure infrastructure overrides as needed. For example:
#
# infrastructure:
#   services:
#     postgres:
#       host: custom-host  # Override postgres host
#   container_naming_pattern: "{{project}}_{{service}}"  # Custom naming
#
# phlo-api authorization policy:
#
# api:
#   authorization:
#     backend: default
#     mode: required
#   audit: true  # opt in to durable, signed audit of API access decisions
#
# services:
#   phlo-api:
#     authorization:
#       backend: default
#       mode: required
#
# Project capability defaults:
capabilities:
  defaults:
    table_store: iceberg
    query_engine: trino
#
# Secrets belong in the project's secrets: set them with `phlo secrets set NAME`.
"""


def project_config(name: str, description: str) -> str:
    """The text of a new project's phlo.yaml."""
    return PHLO_CONFIG_TEMPLATE.format(
        # Quoted where YAML would read something else, such as a number.
        name=yaml_line(name),
        description=json.dumps(description, ensure_ascii=False),
    )
