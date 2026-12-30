"""What reports add to the images that build them: the browser that prints a PDF."""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING, Any

from phlo.plugins.base.image_build import ImageBuildContribution

if TYPE_CHECKING:
    from pathlib import Path

# Docker does not let a process make the namespaces that Chromium's own sandbox needs,
# and its /dev/shm is small. It opens nothing but reports, which hold no HTML of their
# authors, inside a container that drops privileges.
RUNTIME = r"""
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /etc/chromium.d \
    && echo 'export CHROMIUM_FLAGS="$CHROMIUM_FLAGS --no-sandbox --disable-dev-shm-usage"' \
        > /etc/chromium.d/phlo-reports
"""


def _read(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def uses_reports(project_root: Path) -> bool:
    """Return whether the project itself asks for phlo-reports.

    Merely having phlo-reports in this environment, as a checkout of phlo does, builds nothing.
    """
    document = _read(project_root / "pyproject.toml")
    for text in document.get("project", {}).get("dependencies") or []:
        name, _, rest = text.partition("[")
        if text.replace("_", "-").lower().startswith("phlo-reports") or (
            name.strip().lower() == "phlo" and "reports" in rest.partition("]")[0]
        ):
            return True
    # A lock file also names what phlo could add, so only the packages it installs count.
    packages = _read(project_root / "uv.lock").get("package") or []
    return any(package.get("name") == "phlo-reports" for package in packages)


def image_build(project_root: Path) -> ImageBuildContribution | None:
    """Return the browser for the images of a project that uses reports."""
    if not uses_reports(project_root):
        return None
    return ImageBuildContribution(
        name="phlo-reports", extension_points=("phlo-runtime",), runtime=RUNTIME
    )


__all__ = ["image_build", "uses_reports"]
