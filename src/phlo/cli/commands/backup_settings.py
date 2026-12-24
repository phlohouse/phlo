"""Writes one key of the ``backup`` block in phlo.yaml, for the commands that turn it on or off."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click
import yaml

from phlo.config.project import clear_config_cache
from phlo.config.project_file import read_project_document, write_project_document


def set_backup_setting(key: str, value: Any) -> None:
    """Set (or with None remove) ``backup.<key>`` in phlo.yaml, validating the result."""
    from phlo.config_schema import BackupConfig

    root = Path.cwd()
    try:
        config = read_project_document(root)
    except (OSError, yaml.YAMLError) as exc:
        raise click.ClickException(f"phlo.yaml cannot be read: {exc}") from exc
    block = dict(config.get("backup") or {})
    if value is None:
        block.pop(key, None)
    else:
        block[key] = value
    BackupConfig.model_validate(block)
    changed = {**config, "backup": block}
    if not block:
        del changed["backup"]
    write_project_document(root, changed)
    clear_config_cache()
