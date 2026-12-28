"""What reports add to the images that build them: the browser that prints a PDF."""

from __future__ import annotations

from pathlib import Path

from phlo.plugins.base.image_build import ImageBuildContribution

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


def image_build(project_root: Path) -> ImageBuildContribution:
    """Return the browser for the images of a project that has phlo-reports."""
    return ImageBuildContribution(
        name="phlo-reports", extension_points=("phlo-runtime",), runtime=RUNTIME
    )


__all__ = ["image_build"]
