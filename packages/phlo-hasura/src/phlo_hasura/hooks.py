"""Hasura hooks for auto-configuration.

This module provides hook functions for automatically configuring Hasura
during project initialization or deployment. It handles environment loading
and table tracking operations.

The hooks are designed to be called from the phlo CLI or programmatically
to automate Hasura setup.

Example:
    $ python -m phlo_hasura.hooks track-tables
    $ python -m phlo_hasura.hooks track-tables api,marts

Functions:
    track_tables: Auto-track tables in the specified schema(s).
    _load_env_files: Load environment variables from .phlo/.env files.

Logs through phlo.logging and performs table tracking via phlo_hasura.track.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from phlo.config.project_secrets import project_env_layers
from phlo.logging import get_logger, setup_logging

logger = get_logger(__name__)


def _load_env_files() -> None:
    """Load legacy, overrides, and secrets environment layers for Hasura hooks.

    With dotenv installed, local layers override previous values. The minimal
    fallback retains existing environment variables.
    """
    phlo_dir = Path.cwd() / ".phlo"
    # project_env_layers decrypts the secrets layer when it is encrypted.
    for index, (_, values) in enumerate(project_env_layers(phlo_dir, strip_quotes=True)):
        for key, value in values.items():
            if index > 0:
                os.environ[key] = value
            else:
                os.environ.setdefault(key, value)


def track_tables(schemas: list[str]) -> None:
    """Track every table of the given schemas and let readers query them.

    Raises RuntimeError naming what could not be configured, so the service
    hook reports it.
    """
    from phlo_hasura.track import auto_track

    failed: list[str] = []
    for schema in schemas:
        results = auto_track(schema=schema, verbose=False)
        failed += [
            f"{kind} {name if isinstance(name, str) else '.'.join(name)} in {schema}"
            for kind, items in results.items()
            for name, ok in items.items()
            if not ok
        ]
    if failed:
        raise RuntimeError(f"Hasura could not configure {', '.join(failed)}")


if __name__ == "__main__":
    setup_logging()

    # Load env files before running hooks
    _load_env_files()

    if len(sys.argv) > 1 and sys.argv[1] == "track-tables":
        from phlo_hasura.track import published_schema

        requested = sys.argv[2] if len(sys.argv) > 2 else published_schema()
        track_tables([name.strip() for name in requested.split(",") if name.strip()])
    else:
        logger.info("Usage: python -m phlo_hasura.hooks track-tables [schemas]")
        logger.info("  schemas: comma-separated list; default is the published schema (marts)")
