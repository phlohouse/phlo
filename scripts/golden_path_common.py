#!/usr/bin/env python3
"""Shared harness utilities for the golden-path scripts.

Stdlib-only so both drivers run on a bare interpreter. The generic helpers
(logging, process execution, HTTP probes, ports, env-file editing) have one
implementation in ``packages/phlo-testing/src/phlo_testing/harness_core.py``,
loaded here by file path so the scripts never import an installed package.
Only the Docker checks, plugin install and env layering that the scripts need
on a bare interpreter live in this file.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

_CORE_PATH = (
    Path(__file__).resolve().parents[1]
    / "packages"
    / "phlo-testing"
    / "src"
    / "phlo_testing"
    / "harness_core.py"
)
_CORE_MODULE = "phlo_golden_path_harness_core"


# How phlo reads its own env files; the module imports nothing but the standard library.
_DOTENV_PATH = Path(__file__).resolve().parents[1] / "src" / "phlo" / "config" / "dotenv.py"


def _load(name: str, path: Path):
    loaded = sys.modules.get(name)
    if loaded is not None:
        return loaded
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load harness helpers from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_core = _load(_CORE_MODULE, _CORE_PATH)
parse_dotenv = _load("phlo_golden_path_dotenv", _DOTENV_PATH).parse_dotenv

log = _core.log
log_step = _core.log_step
log_success = _core.log_success
log_error = _core.log_error
log_warning = _core.log_warning
log_info = _core.log_info
force_remove_directory = _core.force_remove_directory
check_port_in_use = _core.check_port_in_use
find_available_port = _core.find_available_port
resolve_port = _core.resolve_port
run_command = _core.run_command
run_phlo = _core.run_phlo
setup_project_venv = _core.setup_project_venv
wait_for_http = _core.wait_for_http
wait_for_tcp = _core.wait_for_tcp
http_get = _core.http_get
http_get_basic = _core.http_get_basic
http_get_bearer = _core.http_get_bearer
http_post = _core.http_post
extract_openmetadata_token = _core.extract_openmetadata_token
openmetadata_login = _core.openmetadata_login
openmetadata_get_with_fallback = _core.openmetadata_get_with_fallback
read_env_file = _core.read_env_file
upsert_env_file = _core.upsert_env_file
write_file = _core.write_file


def container_cli() -> str:
    """Return the container CLI the run uses: PHLO_CONTAINER_BACKEND, else docker.

    The harness follows the same environment override as `phlo`, so a Podman
    run never touches a Docker daemon that happens to be on the host.
    """
    selected = os.environ.get("PHLO_CONTAINER_BACKEND", "").strip()
    return selected if selected in {"docker", "podman"} else "docker"


def cleanup_phlo_containers() -> int:
    """Stop and remove containers whose names match phlo."""
    result = subprocess.run(
        [container_cli(), "ps", "-aq", "--filter", "name=phlo"],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    container_ids = [line for line in result.stdout.splitlines() if line]
    if not container_ids:
        return 0

    subprocess.run(
        [container_cli(), "stop", *container_ids],
        capture_output=True,
        timeout=60,
        check=True,
    )
    subprocess.run(
        [container_cli(), "rm", *container_ids],
        capture_output=True,
        timeout=60,
        check=True,
    )
    return len(container_ids)


def verify_bind_mount_visibility(path: Path) -> tuple[bool, str]:
    """Verify Docker can see files from a host path via bind mount."""
    marker = f".phlo_bind_check_{int(time.time())}"
    target_path = path.resolve()
    marker_path = target_path / marker

    try:
        target_path.mkdir(parents=True, exist_ok=True)
        marker_path.write_text("ok\n")
        result = subprocess.run(
            [
                container_cli(),
                "run",
                "--rm",
                "-v",
                f"{target_path}:/mnt:ro",
                # Fully qualified: Podman refuses unqualified short names
                # unless the host configures a search registry.
                "docker.io/library/alpine:3.24.1",
                "sh",
                "-lc",
                f"test -f /mnt/{marker}",
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0:
            return True, ""
        detail = result.stderr.strip() or result.stdout.strip() or "unknown bind mount error"
        return False, detail
    except Exception as exc:
        return False, str(exc)
    finally:
        marker_path.unlink(missing_ok=True)


def install_plugin(
    plugin_name: str,
    *,
    project_dir: Path,
    phlo_source: Path,
    python_exe: Path,
) -> bool:
    """Install a phlo plugin into the project venv using uv.

    Returns True if successful, False otherwise.
    """
    # Check if the plugin package exists in phlo source
    plugin_pkg = phlo_source / "packages" / f"phlo-{plugin_name}"
    if not plugin_pkg.exists():
        log_warning(f"Plugin package not found: {plugin_pkg}")
        return False

    log_info(f"Installing plugin: {plugin_name}")
    try:
        run_command(
            ["uv", "pip", "install", "--python", str(python_exe), "-e", str(plugin_pkg)],
            cwd=project_dir,
            timeout=180,
        )
        return True
    except Exception as e:
        log_warning(f"Failed to install plugin {plugin_name}: {e}")
        return False


def project_env_paths(phlo_dir: Path) -> tuple[Path, ...]:
    """Return environment layers in precedence order (mirrors phlo.config.layout)."""
    return (
        phlo_dir / ".env",
        phlo_dir / ".env.local",
        phlo_dir / "overrides" / ".env",
        phlo_dir / "secrets" / ".env",
    )


# Mirrors phlo.config.project_secrets.ENCRYPTED_SECRETS_FILE: new projects keep
# their secrets SOPS/age-encrypted here instead of in .phlo/secrets/.env.
ENCRYPTED_SECRETS_FILE = "secrets.sops.env"


def secrets_encrypted(phlo_dir: Path) -> bool:
    """Whether the project keeps its secrets encrypted (the default for new projects)."""
    return (phlo_dir / ENCRYPTED_SECRETS_FILE).is_file()


def decrypted_secrets(phlo_dir: Path, phlo: Sequence[str]) -> dict[str, str]:
    """Read encrypted secrets through ``phlo secrets export`` (``phlo`` is its argv prefix)."""
    result = subprocess.run(
        [*phlo, "secrets", "export"],
        cwd=phlo_dir.parent,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"phlo secrets export failed: {result.stderr.strip()[-500:]}")
    return parse_dotenv(result.stdout)


def secrets_exec_prefix(phlo_dir: Path, phlo: Sequence[str]) -> list[str]:
    """Prefix that gives a command (such as docker compose) the project's secrets.

    Needed when the secrets are encrypted, and whenever the generated Compose
    file takes them from ``PHLO_PROJECT_SECRETS``, which only phlo sets. A
    project generated by an earlier release reads its plaintext file directly.
    """
    compose = phlo_dir / "docker-compose.yml"
    reads_variable = compose.is_file() and "PHLO_PROJECT_SECRETS" in compose.read_text(
        encoding="utf-8"
    )
    if secrets_encrypted(phlo_dir) or reads_variable:
        return [*phlo, "secrets", "exec", "--"]
    return []


def read_project_env(phlo_dir: Path, phlo: Sequence[str] | None = None) -> dict[str, str]:
    """Read and merge every environment layer, later layers winning.

    Encrypted secrets are decrypted with ``phlo secrets export``, so ``phlo``
    (the argv prefix that runs the project's phlo) is required for them.
    """
    values: dict[str, str] = {}
    for path in project_env_paths(phlo_dir):
        if path.is_file():
            values.update(read_env_file(path))
    if secrets_encrypted(phlo_dir):
        if phlo is None:
            raise RuntimeError("the project's secrets are encrypted; pass the phlo command")
        values.update(decrypted_secrets(phlo_dir, phlo))
    return values


def settings_env_path(phlo_dir: Path) -> Path:
    """Where a harness adds project settings: the plaintext secrets layer if the
    project has one (it wins over the defaults), else the defaults layer."""
    secrets = env_destination(phlo_dir, "secrets", ".env.local")
    if secrets.is_file() or not secrets_encrypted(phlo_dir):
        return secrets
    return env_destination(phlo_dir, "overrides", ".env")


# Mirrors phlo.config.layout.SHARED_LAYOUT_MARKER; these scripts run on a bare
# Python interpreter and must not import from the phlo package itself.
SHARED_LAYOUT_MARKER = "# Phlo shared layout v1"


def env_destination(phlo_dir: Path, directory: str, legacy: str) -> Path:
    """Return the env destination for the project's current layout."""
    path = phlo_dir / directory / ".env"
    marker = phlo_dir / ".gitignore"
    if path.exists() or (marker.is_file() and SHARED_LAYOUT_MARKER in marker.read_text()):
        return path
    return phlo_dir / legacy


def apply_env_updates(phlo_dir: Path, updates: dict[str, str]) -> None:
    """Apply env updates to the defaults layer and, when plaintext, the secrets layer.

    Encrypted secrets are left alone: these are settings, not credentials, and
    a plaintext secrets file beside the encrypted one would be refused.
    """
    destinations = [env_destination(phlo_dir, "overrides", ".env")]
    if not secrets_encrypted(phlo_dir):
        destinations.append(env_destination(phlo_dir, "secrets", ".env.local"))
    for destination in destinations:
        upsert_env_file(destination, updates)
