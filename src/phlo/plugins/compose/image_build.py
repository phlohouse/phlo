"""Collect installed packages' image build contributions and apply them.

See :mod:`phlo.plugins.base.image_build` for the contract. Contributions come
from the ``phlo.image_builds`` entry point group; a contributor that fails is a
hard error, so an image is never silently built without what a package needs.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from phlo.plugins.base.image_build import (
    STATE_LABEL,
    IMAGE_BUILD_ENTRY_POINT_GROUP,
    RUNTIME_MARKER,
    STAGES_MARKER,
    ImageBuildContribution,
)


def image_build_contributions(project_root: Path) -> tuple[ImageBuildContribution, ...]:
    """Return what the installed packages contribute to this project's images, by name."""
    found: dict[str, ImageBuildContribution] = {}
    for entry_point in sorted(
        entry_points(group=IMAGE_BUILD_ENTRY_POINT_GROUP), key=lambda item: item.name
    ):
        try:
            contribution = entry_point.load()(project_root)
        except Exception as exc:
            raise ValueError(
                f"image build contribution {entry_point.name!r} ({entry_point.value}) failed: {exc}"
            ) from exc
        if contribution is None:
            continue
        if not isinstance(contribution, ImageBuildContribution):
            raise ValueError(
                f"image build contribution {entry_point.name!r} returned "
                f"{type(contribution).__name__}, not ImageBuildContribution"
            )
        if contribution.name in found:
            raise ValueError(f"two packages contribute image builds named {contribution.name!r}")
        found[contribution.name] = contribution
    return tuple(found.values())


def extension_point(build: Mapping[str, Any] | None) -> str | None:
    """Return the extension point a service's ``build:`` block offers, if any."""
    value = (build or {}).get("extension_point")
    return value if isinstance(value, str) and value else None


def contributions_for(
    point: str | None, contributions: Iterable[ImageBuildContribution]
) -> list[ImageBuildContribution]:
    """Return the contributions that extend ``point``, in a stable order."""
    if point is None:
        return []
    return [item for item in contributions if point in item.extension_points]


def _replace_marker(text: str, marker: str, blocks: Sequence[str], dockerfile: str) -> str:
    lines = text.splitlines(keepends=True)
    hits = [index for index, line in enumerate(lines) if line.strip() == marker]
    if len(hits) != 1:
        raise ValueError(f"{dockerfile} must contain the line {marker!r} exactly once")
    index = hits[0] + 1
    body = "".join("\n" + block.strip("\n") + "\n" for block in blocks if block.strip())
    # The marker stays, so an image without contributions is byte-identical to
    # the bundled Dockerfile and a rendered one shows where the additions start.
    return "".join([*lines[:index], body, *lines[index:]])


def render_dockerfile(
    text: str,
    contributions: Sequence[ImageBuildContribution],
    *,
    dockerfile: str = "Dockerfile",
) -> str:
    """Insert the contributions' stages and runtime steps after the extension markers."""
    stages = []
    runtime = []
    for item in contributions:
        if item.stages.strip():
            stages.append(f"# Contributed by {item.name}.\n{item.stages}")
        if item.runtime.strip():
            runtime.append(f"# Contributed by {item.name}.\n{item.runtime}")
    text = _replace_marker(text, STAGES_MARKER, stages, dockerfile)
    return _replace_marker(text, RUNTIME_MARKER, runtime, dockerfile)


def contributed_build_args(
    contributions: Iterable[ImageBuildContribution],
) -> dict[str, str]:
    """Return Compose build arguments for the contributions (the shell or .env wins)."""
    args: dict[str, str] = {}
    for item in contributions:
        for key, value in item.build_args.items():
            if key in args:
                raise ValueError(f"two image build contributions set build argument {key!r}")
            args[key] = f"${{{key}:-{value}}}"
    return args


def contributed_state_paths(contributions: Iterable[ImageBuildContribution]) -> list[str]:
    """Return the project-relative state directories the contributions write, sorted."""
    return sorted({path for item in contributions for path in item.state_paths})


def apply_state_label(config: dict[str, Any], paths: Sequence[str]) -> None:
    """Record contributed state paths on a service's Compose labels."""
    if not paths:
        return
    labels = config.get("labels")
    value = ",".join(paths)
    if isinstance(labels, list):
        config["labels"] = [
            *(item for item in labels if not str(item).startswith(f"{STATE_LABEL}=")),
            f"{STATE_LABEL}={value}",
        ]
    else:
        config["labels"] = {**(labels or {}), STATE_LABEL: value}


__all__ = [
    "STATE_LABEL",
    "apply_state_label",
    "contributed_state_paths",
    "contributed_build_args",
    "contributions_for",
    "extension_point",
    "image_build_contributions",
    "render_dockerfile",
]
