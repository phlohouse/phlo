"""Utilities for phlo test harnesses.

Re-exports the stdlib-only helpers from ``phlo_testing.harness_core`` (shared
with the repo's golden-path scripts) and adds the pieces that need the phlo
package itself. These helpers deliberately live inside the installed package
so ``phlo-testing`` never loads repo-only scripts such as
``scripts/run_golden_path.py`` (which only resolves inside a repository
checkout, not from a pip-installed package).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.config.layout import env_defaults_path, env_secrets_path
from phlo.config.project_secrets import is_managed, secrets_form, update_project_secrets

from phlo_testing.harness_core import (
    check_port_in_use,
    extract_openmetadata_token,
    find_available_port,
    force_remove_directory,
    http_get,
    http_get_basic,
    http_get_bearer,
    http_post,
    log,
    log_error,
    log_info,
    log_step,
    log_success,
    log_warning,
    openmetadata_get_with_fallback,
    openmetadata_login,
    read_env_file,
    resolve_port,
    run_command,
    run_phlo,
    setup_project_venv,
    upsert_env_file,
    wait_for_http,
    wait_for_tcp,
    write_file,
)

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "apply_env_updates",
    "check_port_in_use",
    "extract_openmetadata_token",
    "find_available_port",
    "force_remove_directory",
    "http_get",
    "http_get_basic",
    "http_get_bearer",
    "http_post",
    "log",
    "log_error",
    "log_info",
    "log_step",
    "log_success",
    "log_warning",
    "openmetadata_get_with_fallback",
    "openmetadata_login",
    "read_env_file",
    "resolve_port",
    "run_command",
    "run_phlo",
    "setup_project_venv",
    "upsert_env_file",
    "wait_for_http",
    "wait_for_tcp",
    "write_file",
]


def apply_env_updates(phlo_dir: Path, updates: dict[str, str]) -> None:
    """Apply env updates to defaults and secrets in the project's active layout."""
    defaults = env_defaults_path(phlo_dir)
    defaults.parent.mkdir(parents=True, exist_ok=True)
    upsert_env_file(defaults, updates)
    if is_managed(secrets_form(phlo_dir)):
        update_project_secrets(phlo_dir, updates)
        return
    secrets = env_secrets_path(phlo_dir)
    secrets.parent.mkdir(parents=True, exist_ok=True)
    upsert_env_file(secrets, updates)
