"""Writes one key of the ``backup`` block in phlo.yaml, for the commands that turn it on or off."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from phlo.config.project import clear_config_cache
from phlo.config.yaml_blocks import render_changes


def set_backup_setting(key: str, value: Any) -> None:
    """Set (or with None remove) ``backup.<key>`` in phlo.yaml, validating the result."""
    from phlo.config_schema import BackupConfig
    from phlo.yaml_reader import load_yaml

    path = Path.cwd() / "phlo.yaml"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    config = load_yaml(text) or {}
    if not isinstance(config, dict):
        raise click.ClickException("phlo.yaml is not a mapping")
    block = dict(config.get("backup") or {})
    if value is None:
        block.pop(key, None)
    else:
        block[key] = value
    BackupConfig.model_validate(block)
    changed = {**config, "backup": block}
    if not block:
        del changed["backup"]
    path.write_text(render_changes(text, changed), encoding="utf-8")
    clear_config_cache()
