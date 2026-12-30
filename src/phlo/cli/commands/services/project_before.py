"""The project's files and packages as they were, to put back when a change does not work."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.cli.commands.services.utils import UV_LOCK_METADATA_FILES, PlannedStack
from phlo.config.layout import (
    OLD_ACCESS,
    POLICIES_FILE,
    ROLES_FILE,
    env_defaults_path,
    env_secrets_path,
)
from phlo.config.project_file import project_file_names
from phlo.config.project_secrets import encrypted_secrets_path
from phlo.config.secret_ages import RECORD
from phlo.installed_packages import installed_packages
from phlo.logging import get_logger
from phlo.operations.generated_stack import BASELINE
from phlo.plugins.compose.artifacts import HOST_OVERRIDES
from phlo.plugins.compose.tls import CA_BUNDLE_FILE, TRUSTSTORE_FILE, tls_services

if TYPE_CHECKING:
    from collections.abc import Iterable

logger = get_logger(__name__)

# Access rules are here because leftover ones stop Observatory's setup the next time.
_PROJECT_FILES = (
    "pyproject.toml",
    "uv.lock",
    ROLES_FILE,
    POLICIES_FILE,
    # A start moves them from here, and a start that fails has to move them back.
    *(f"{OLD_ACCESS}/{Path(name).name}" for name in (ROLES_FILE, POLICIES_FILE)),
)


@dataclass(slots=True)
class ProjectBefore:
    """Exact copies of the files a change may touch, and the installed packages."""

    # Content and mode of each file; None for one that was not there.
    files: dict[Path, tuple[bytes, int] | None] = field(default_factory=dict)
    packages: frozenset[str] = frozenset()
    settings: frozenset[Path] = frozenset()

    @classmethod
    def of(cls, root: Path) -> ProjectBefore:
        """Keep the files that say what the project is, and which packages it has."""
        settings = frozenset(root / name for name in project_file_names(root))
        before = cls(packages=frozenset(installed_packages()), settings=settings)
        before.keep([*settings, *(root / name for name in _PROJECT_FILES)])
        return before

    def keep(self, paths: Iterable[Path]) -> None:
        for path in paths:
            if path in self.files:
                continue
            self.files[path] = (
                (path.read_bytes(), path.stat().st_mode & 0o777) if path.is_file() else None
            )

    def keep_generated(self, phlo_dir: Path, stack: PlannedStack) -> None:
        """Keep what writing a stack replaces."""
        self.keep(
            [
                phlo_dir / "docker-compose.yml",
                phlo_dir / HOST_OVERRIDES,
                phlo_dir / BASELINE,
                env_defaults_path(phlo_dir),
                env_secrets_path(phlo_dir),
                encrypted_secrets_path(phlo_dir),
                phlo_dir / RECORD,
                phlo_dir / ".dockerignore",
                *(phlo_dir / name for name in UV_LOCK_METADATA_FILES),
                *(
                    phlo_dir / "certs" / name
                    for name in ("ca.crt", "ca.key", CA_BUNDLE_FILE, TRUSTSTORE_FILE)
                ),
                *(
                    phlo_dir / "certs" / service / name
                    for service in tls_services(stack.services)
                    for name in ("server.crt", "server.key")
                ),
            ]
        )
        planned = stack.files
        self.keep(path for path in (phlo_dir / "certs").rglob("*") if path.is_file())
        self.keep(phlo_dir / name for name in [*planned.files, *planned.removed])
        for directory in planned.directories:
            self.keep(path for path in (phlo_dir / directory).rglob("*") if path.is_file())

    def put_back(self, *, settings: bool = True) -> None:
        """Write every file as it was, and take out the packages that came since.

        Without ``settings``, the settings files stay as they are now, for when someone else
        edited them.
        """
        for path, kept in self.files.items():
            if path in self.settings and not settings:
                continue
            if kept is None:
                path.unlink(missing_ok=True)
                continue
            content, mode = kept
            if path.is_file() and path.read_bytes() == content:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            # A new file is private from its first byte: it may hold passwords.
            with os.fdopen(
                os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb"
            ) as file:
                file.write(content)
            path.chmod(mode)
        uninstall(sorted(set(installed_packages()) - self.packages))


def uninstall(packages: list[str]) -> None:
    """Take packages out of this environment again; a failure leaves them unused, not broken."""
    if not packages:
        return
    uv = shutil.which("uv")
    command = (
        [uv, "pip", "uninstall", "--python", sys.executable]
        if uv
        else [sys.executable, "-m", "pip", "uninstall", "--yes"]
    )
    done = subprocess.run([*command, *packages], capture_output=True, text=True, check=False)
    if done.returncode:
        logger.warning("service_package_uninstall_failed", packages=packages, error=done.stderr)
