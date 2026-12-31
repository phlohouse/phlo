"""Writes one key of a block in phlo.yaml, for the commands that turn it on or off."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click
import yaml
from pydantic import BaseModel

from phlo.config.project import clear_config_cache
from phlo.config.project_file import read_project_document, write_project_document


def set_backup_setting(key: str, value: Any) -> None:
    """Set (or with None remove) ``backup.<key>`` in phlo.yaml, validating the result."""
    from phlo.config_schema import BackupConfig

    _set("backup", BackupConfig, key, value)


def set_upkeep_setting(key: str, value: Any) -> None:
    """The same for ``upkeep.<key>``."""
    from phlo.config_schema import UpkeepConfig

    _set("upkeep", UpkeepConfig, key, value)


def _set(name: str, model: type[BaseModel], key: str, value: Any) -> None:
    root = Path.cwd()
    try:
        config = read_project_document(root)
    except (OSError, yaml.YAMLError) as exc:
        raise click.ClickException(f"phlo.yaml cannot be read: {exc}") from exc
    block = dict(config.get(name) or {})
    if value is None:
        block.pop(key, None)
    else:
        block[key] = value
    model.model_validate(block)
    changed = {**config, name: block}
    if not block:
        del changed[name]
    write_project_document(root, changed)
    clear_config_cache()
