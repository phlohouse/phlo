"""Images that run Python as a non-root user ship compiled bytecode.

The API and Dagster processes cannot write ``__pycache__`` into the image's
site-packages, so a module the image does not precompile is compiled again in
every process that imports it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.core_regression

ROOT = Path(__file__).resolve().parents[2]
IMAGES = {
    "phlo-api": ROOT / "packages/phlo-api/src/phlo_api/Dockerfile",
    "dagster": ROOT / "packages/phlo-dagster/src/phlo_dagster/Dockerfile",
}


@pytest.mark.parametrize("image", sorted(IMAGES))
def test_site_packages_are_compiled_after_the_last_install(image: str) -> None:
    lines = IMAGES[image].read_text().splitlines()
    installs = [index for index, line in enumerate(lines) if "uv pip install" in line]
    compiles = [
        index
        for index, line in enumerate(lines)
        if "compileall" in line and "site-packages" in "\n".join(lines[index - 3 : index + 1])
    ]

    assert compiles, f"{image} does not precompile its site-packages"
    assert compiles[-1] > installs[-1], f"{image} installs packages after compiling"
