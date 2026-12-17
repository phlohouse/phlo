"""Put the Phlo Transform engine into the stack's images when a project uses it.

Registered under the ``phlo.image_builds`` entry point. Images that offer the
``phlo-runtime`` extension point (Dagster and the Phlo API) copy the pinned
engine from its published image, by digest, so no Rust is compiled. Setting
``PHLO_TRANSFORM_REF`` to another engine commit compiles that one instead,
and an approved prebuilt binary (``PHLO_TRANSFORM_BINARY`` with its SHA-256)
replaces both. A project that does not use phlo-transform gets nothing, and
its images stay the published ones.
"""

from __future__ import annotations

from pathlib import Path

from phlo.config.transformation import active_transformation_provider
from phlo.plugins.base.image_build import ImageBuildContribution

from phlo_transform.binary import ENGINE_IMAGE, SOURCE_REPOSITORY
from phlo_transform.settings import get_settings
from phlo_transform.workspace import discover_workspaces

RUST_TOOLCHAIN = "1.93.0"

# Three stages, applied in this order by the runtime step: the pinned engine
# image (a scratch image holding /phlo-transform, built on manylinux_2_28 so it
# runs on the runtime's glibc); a compile of another revision when
# PHLO_TRANSFORM_REF names one (empty otherwise, and cached until the revision
# or extra CAs change); and an approved prebuilt engine from the build context
# (PHLO_TRANSFORM_BINARY + PHLO_TRANSFORM_SHA256). The compile starts from
# phlo-runtime-base so its binary matches the runtime's glibc.
STAGES = """\
FROM {image} AS phlo-transform-prebuilt

FROM phlo-runtime-base AS phlo-transform-build

ARG PHLO_TRANSFORM_REF=""
ARG PHLO_TRANSFORM_BINARY=""
ARG PHLO_TRANSFORM_REPOSITORY="{repository}"
ARG PHLO_TRANSFORM_RUST_TOOLCHAIN="{toolchain}"

COPY --from=phlo-build-context /opt/phlo-build-context/certs/ /usr/local/share/ca-certificates/phlo/
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
# hadolint ignore=DL3008
RUN set -eux; \\
    mkdir -p /opt/phlo-transform/bin; \\
    if [ -n "$PHLO_TRANSFORM_REF" ] && [ -z "$PHLO_TRANSFORM_BINARY" ]; then \\
        [[ "$PHLO_TRANSFORM_REF" =~ ^[0-9a-f]{{40}}$ ]] || {{ echo "PHLO_TRANSFORM_REF must be a full commit SHA, got: $PHLO_TRANSFORM_REF" >&2; exit 1; }}; \\
        apt-get update; \\
        apt-get install --yes --no-install-recommends build-essential ca-certificates curl git pkg-config; \\
        update-ca-certificates; \\
        export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt CARGO_HOME=/opt/cargo RUSTUP_HOME=/opt/rustup; \\
        curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \\
            | sh -s -- -y --no-modify-path --profile minimal --default-toolchain "$PHLO_TRANSFORM_RUST_TOOLCHAIN"; \\
        git init -q /tmp/phlo-transform; \\
        git -C /tmp/phlo-transform fetch -q --depth 1 "$PHLO_TRANSFORM_REPOSITORY" "$PHLO_TRANSFORM_REF"; \\
        git -C /tmp/phlo-transform checkout -q FETCH_HEAD; \\
        /opt/cargo/bin/cargo install --locked --path /tmp/phlo-transform/crates/phlo-transform-cli --root /opt/phlo-transform; \\
        /opt/phlo-transform/bin/phlo-transform --version; \\
    fi

FROM phlo-build-context AS phlo-transform-approved

ARG PHLO_TRANSFORM_BINARY=""
ARG PHLO_TRANSFORM_SHA256=""

RUN set -eu; \\
    mkdir -p /opt/phlo-transform-approved; \\
    if [ -n "$PHLO_TRANSFORM_BINARY" ]; then \\
        test -n "$PHLO_TRANSFORM_SHA256" || {{ echo "PHLO_TRANSFORM_BINARY needs PHLO_TRANSFORM_SHA256" >&2; exit 1; }}; \\
        printf '%s  %s\\n' "$PHLO_TRANSFORM_SHA256" "$PHLO_TRANSFORM_BINARY" > /tmp/phlo-transform.sha256; \\
        sha256sum -c /tmp/phlo-transform.sha256; \\
        install -m 0755 "$PHLO_TRANSFORM_BINARY" /opt/phlo-transform-approved/phlo-transform; \\
    fi
""".format(image=ENGINE_IMAGE, repository=SOURCE_REPOSITORY, toolchain=RUST_TOOLCHAIN)

# Rejects an engine that cannot run in this image at build time, not on first use.
RUNTIME = """\
COPY --from=phlo-transform-prebuilt /phlo-transform /usr/local/bin/phlo-transform
COPY --from=phlo-transform-build /opt/phlo-transform/bin/ /usr/local/bin/
COPY --from=phlo-transform-approved /opt/phlo-transform-approved/ /usr/local/bin/
RUN phlo-transform --version
"""


def uses_transform(project_root: Path) -> bool:
    """Return whether the project selects phlo-transform or carries a transform workspace.

    Merely having the package installed costs no engine build.
    """
    if active_transformation_provider(project_root) == "transform":
        return True
    return bool(get_settings(project_root).root or discover_workspaces(project_root))


# Where the engine keeps its state by default, relative to its workspace
# (``phlo-transform --state-url`` / ``PHLO_STATE_URL`` move it).
ENGINE_STATE_DIR = Path(".phlo") / "transform"


def state_paths(project_root: Path) -> tuple[str, ...]:
    """Return the project-relative engine state directories of the project's workspaces.

    Registered under the ``phlo.project_state`` entry point; a project that
    does not use phlo-transform has none.

    The engine records each model's built version next to its workspace, so a
    backup that restores the tables must restore this record with them; a
    restored older table under newer state would be skipped as up to date.
    """
    if not uses_transform(project_root):
        return ()
    root = project_root.resolve()
    settings = get_settings(project_root)
    configured = Path(settings.root).expanduser() if settings.root else None
    if configured is not None:
        workspaces = [configured if configured.is_absolute() else root / configured]
    else:
        workspaces = [path.resolve() for path in discover_workspaces(project_root)] or [root]
    found = []
    for workspace in workspaces:
        try:
            relative = workspace.resolve().relative_to(root)
        except ValueError:
            continue
        found.append((relative / ENGINE_STATE_DIR).as_posix())
    return tuple(sorted(set(found)))


def image_build(project_root: Path) -> ImageBuildContribution | None:
    """Return the engine build for the images of a project that uses phlo-transform."""
    if not uses_transform(project_root):
        return None
    return ImageBuildContribution(
        name="phlo-transform",
        extension_points=("phlo-runtime",),
        stages=STAGES,
        runtime=RUNTIME,
        build_args={
            # Empty: copy the pinned engine image. A commit SHA compiles that commit.
            "PHLO_TRANSFORM_REF": "",
            "PHLO_TRANSFORM_BINARY": "",
            "PHLO_TRANSFORM_SHA256": "",
        },
    )


__all__ = ["image_build", "state_paths", "uses_transform"]
