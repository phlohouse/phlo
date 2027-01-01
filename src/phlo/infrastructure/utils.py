"""Utility functions for CLI services that can be safely imported by plugins.

Deliberately dependency-light (yaml + logging only). Missing or malformed
env/config files never raise: they log a warning and fall back to defaults
derived from the current directory name.
"""

import re
from pathlib import Path

import yaml

from phlo.config.dotenv import parse_dotenv
from phlo.config.project_file import read_project_document
from phlo.logging_context import get_logger

logger = get_logger(__name__)


def parse_env_file(path: Path) -> dict[str, str]:
    """The variables a dotenv file sets; none when it is missing or cannot be read."""
    if not path.exists():
        return {}
    try:
        return parse_dotenv(path.read_text(encoding="utf-8"))
    except OSError:
        logger.warning("env_file_read_failed", path=str(path), exc_info=True)
        return {}


def get_project_config() -> dict:
    """Load phlo.yaml configuration."""
    config_path = Path.cwd() / "phlo.yaml"
    if config_path.exists():
        try:
            return read_project_document(config_path.parent)
        except (OSError, yaml.YAMLError):
            logger.warning("project_config_load_failed", path=str(config_path), exc_info=True)

    fallback_name = Path.cwd().name.lower().replace(" ", "-").replace("_", "-")
    logger.debug("project_config_fallback_used", project_name=fallback_name)
    return {
        "name": fallback_name,
        "description": "phlo data lakehouse",
    }


def compose_project_name(name: str) -> str:
    """Return ``name`` as a Compose project name (lowercase letters, digits, ``-``, ``_``).

    A ``phlo.yaml`` name such as ``"My Lakehouse"`` becomes ``my-lakehouse``;
    a name that is already valid is returned unchanged.
    """
    slug = re.sub(r"[^a-z0-9_-]+", "-", str(name).strip().lower()).strip("-_")
    return slug or "phlo"


def host_label(name: str) -> str:
    """Return ``name`` as one part of a host name, which takes no ``_`` and no spaces."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:63].rstrip("-") or "project"


def stack_name(name: str | None, root: Path) -> str:
    """The Compose project of the lakehouse at ``root``, called after its folder without a name."""
    return compose_project_name(name or root.name.replace("_", "-"))


def get_project_name() -> str:
    """Get the project name for Docker Compose."""
    return stack_name(get_project_config().get("name"), Path.cwd())
