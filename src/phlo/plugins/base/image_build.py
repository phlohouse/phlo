"""Image build contributions: what a package adds to the stack's service images.

A service image that other packages may extend names an extension point in its
manifest (``build.extension_point``) and marks two places in its Dockerfile:

- ``# phlo:image-build-stages``, before the runtime stage, where contributed
  build stages go;
- ``# phlo:image-build-runtime``, inside the runtime stage, where contributed
  runtime instructions go (they run as root, before the image drops privileges).

A package contributes by registering a callable under the ``phlo.image_builds``
entry point group. ``phlo services init`` calls it with the project root; it
returns an :class:`ImageBuildContribution` when the project needs one, or
``None``. Core never names a package: an image carries what the installed,
in-use packages contribute and nothing else.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

IMAGE_BUILD_ENTRY_POINT_GROUP = "phlo.image_builds"

STAGES_MARKER = "# phlo:image-build-stages"
RUNTIME_MARKER = "# phlo:image-build-runtime"
# The Compose label that carries contributed state paths to `phlo backup`.
STATE_LABEL = "phlo.backup.state"

_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_ARG = re.compile(r"[A-Z_][A-Z0-9_]*")


@dataclass(frozen=True, slots=True)
class ImageBuildContribution:
    """What one package adds to the images built for one or more extension points.

    ``stages`` is Dockerfile text holding whole build stages; ``runtime`` is
    Dockerfile instructions for the runtime stage. ``build_args`` are the build
    arguments those instructions read, with the values the project should build
    with; a value set in phlo.yaml ``env:`` (or the shell) wins. An image that
    receives a contribution is always built locally, never pulled, because the
    published image was built without it.

    ``state_paths`` are project-relative directories the contributed tool
    writes while the extended services run (an engine's state store, say).
    They are recorded on those services as the ``phlo.backup.state`` label, so
    ``phlo backup`` keeps them with the data they describe.
    """

    name: str
    extension_points: tuple[str, ...]
    stages: str = ""
    runtime: str = ""
    build_args: Mapping[str, str] = field(default_factory=dict)
    state_paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _NAME.fullmatch(self.name):
            raise ValueError(f"image build contribution name {self.name!r} must be kebab-case")
        if isinstance(self.extension_points, str) or not self.extension_points:
            raise ValueError(f"image build contribution {self.name!r} names no extension points")
        if not (self.stages.strip() or self.runtime.strip()):
            raise ValueError(f"image build contribution {self.name!r} adds nothing")
        for text in (self.stages, self.runtime):
            if STAGES_MARKER in text or RUNTIME_MARKER in text:
                raise ValueError(
                    f"image build contribution {self.name!r} must not contain extension markers"
                )
        if isinstance(self.state_paths, str):
            raise ValueError(
                f"image build contribution {self.name!r}: state_paths must be a tuple of paths"
            )
        for state in self.state_paths:
            path = PurePosixPath(state)
            if (
                not state
                or path.is_absolute()
                or ".." in path.parts
                or path == PurePosixPath(".")
                or "," in state
            ):
                raise ValueError(
                    f"image build contribution {self.name!r}: state path {state!r} must be a "
                    "relative directory inside the project"
                )
        for key, value in self.build_args.items():
            if not _ARG.fullmatch(key):
                raise ValueError(
                    f"image build contribution {self.name!r}: build argument {key!r} "
                    "must be an upper-case identifier"
                )
            if not isinstance(value, str) or any(char in value for char in "${}\n\"'"):
                raise ValueError(
                    f"image build contribution {self.name!r}: build argument {key} "
                    "must be plain text without $, braces, quotes or newlines"
                )


ImageBuildContributor = Callable[[Path], ImageBuildContribution | None]

__all__ = [
    "IMAGE_BUILD_ENTRY_POINT_GROUP",
    "RUNTIME_MARKER",
    "STAGES_MARKER",
    "STATE_LABEL",
    "ImageBuildContribution",
    "ImageBuildContributor",
]
