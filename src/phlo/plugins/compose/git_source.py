"""Service images for a phlo that was installed from a git repository.

The published images hold a release. A phlo installed from git is newer than any of
them, so its images are built from the commit that the project runs.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

from phlo.config.layout import env_defaults_path
from phlo.plugins.base.image_build import ImageBuildContribution
from phlo.plugins.compose.env import update_env_settings

GIT_SOURCE_ENV = "PHLO_GIT_SOURCE"
GIT_COMMIT_ENV = "PHLO_GIT_COMMIT"


@dataclass(frozen=True)
class GitInstall:
    """The repository and commit that an installed package came from."""

    url: str
    commit: str
    requested: str | None = None
    folder: str | None = None


def git_install(package: str = "phlo") -> GitInstall | None:
    """Where ``package`` was installed from, or None when that is not a git repository.

    Raises ``PackageNotFoundError`` when the package is not installed.
    """
    record = metadata.distribution(package).read_text("direct_url.json")
    source = json.loads(record) if record else {}
    git = source.get("vcs_info") or {}
    if git.get("vcs") != "git":
        return None
    return GitInstall(
        source["url"], git["commit_id"], git.get("requested_revision"), source.get("subdirectory")
    )


def git_source_env() -> dict[str, str]:
    """The build settings of the installed phlo; empty for a release or a checkout."""
    try:
        installed = git_install()
    except metadata.PackageNotFoundError:
        return {}
    if installed is None:
        return {}
    return {
        GIT_SOURCE_ENV: f"git+{installed.url}@{installed.commit}",
        GIT_COMMIT_ENV: installed.commit,
    }


def use_installed_phlo(phlo_dir: Path) -> None:
    """Name the installed phlo in the settings that Compose reads.

    Going back to a backup brings its settings back too, and the services must still run
    the phlo that the project has now.
    """
    defaults, compose_file = env_defaults_path(phlo_dir), phlo_dir / "docker-compose.yml"
    if not defaults.is_file() or not compose_file.is_file():
        return
    text, changed = update_env_settings(
        defaults.read_text(encoding="utf-8"),
        git_source_env(),
        compose_file.read_text(encoding="utf-8"),
    )
    if changed:
        defaults.write_text(text, encoding="utf-8")


def built_here(
    build: Mapping[str, Any],
    image: str,
    contributions: Iterable[ImageBuildContribution],
    env_values: Mapping[str, Any],
) -> dict[str, str]:
    """Name the image that is built for the installed commit; empty for a release.

    The name changes with the commit and with what goes into the image, so Compose builds
    it once and again after an update. It is never pulled: no registry has it.
    """
    if not build.get("holds_phlo") or not env_values.get(GIT_COMMIT_ENV):
        return {}
    inputs = {
        "args": {
            name: str(env_values[name])
            for name in sorted(build.get("args") or {})
            if name in env_values and name != GIT_SOURCE_ENV
        },
        "contributed": [
            [item.name, item.stages, item.runtime, sorted(item.build_args.items())]
            for item in contributions
        ],
    }
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:8]
    name = image.rsplit("/", 1)[-1].split(":", 1)[0]
    return {
        "image": f"${{COMPOSE_PROJECT_NAME:-phlo}}/{name}:${{{GIT_COMMIT_ENV}}}-{digest}",
        "pull_policy": "never",
    }
