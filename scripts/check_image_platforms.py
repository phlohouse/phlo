#!/usr/bin/env python3
"""Check that every container image Phlo runs or builds from ships for amd64 and arm64.

Phlo supports Linux on x86-64 and arm64, which covers macOS on Apple Silicon
through Colima, Docker Desktop or Podman machines. Any vendor runtime image in a
package service file, or any base image in a Phlo Dockerfile, that lacks one of
those architectures silently breaks a stack on that host (or runs it under
emulation). This check reads each reference's manifest list from its registry
and fails when a required platform is missing.

``--mirror docker.io=mirror.gcr.io`` reads Docker Hub images through a mirror
(useful when Docker Hub rate-limits anonymous manifest reads).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

# reason: container_security is importable only after the scripts directory is on sys.path.
from container_security import ENV_IMAGE_PATTERN  # noqa: E402

REQUIRED_PLATFORMS = ("linux/amd64", "linux/arm64")
FROM_PATTERN = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(?P<image>\S+)", re.IGNORECASE)
ROOT = Path(__file__).resolve().parents[1]

Inspector = Callable[[str], dict]


def dockerfile_base_images(root: Path) -> dict[str, list[str]]:
    """Return external base images of every package Dockerfile, with their files."""
    found: dict[str, list[str]] = {}
    for dockerfile in sorted((root / "packages").glob("*/src/**/Dockerfile*")):
        stages: set[str] = set()
        for line in dockerfile.read_text(encoding="utf-8").splitlines():
            match = FROM_PATTERN.match(line)
            if match is None:
                continue
            image = match.group("image")
            alias = re.search(r"\sAS\s+(\S+)\s*$", line, re.IGNORECASE)
            if image != "scratch" and image not in stages and "$" not in image:
                found.setdefault(image, []).append(dockerfile.relative_to(root).as_posix())
            if alias:
                stages.add(alias.group(1))
    return found


def prebuilt_service_images(root: Path) -> dict[str, list[str]]:
    """Return digest-pinned images of package services that this repository does not build.

    Images built here (services with a ``build`` block) are published for both
    architectures by build-service-images.yml; everything else, vendor images and
    images from sibling Phlo repositories alike, must already ship both.
    """
    found: dict[str, list[str]] = {}
    for service_file in sorted((root / "packages").glob("*/src/**/*.yaml")):
        try:
            document = yaml.safe_load(service_file.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if not isinstance(document, dict) or isinstance(document.get("build"), dict):
            continue
        image = document.get("image")
        if not isinstance(image, str):
            continue
        match = ENV_IMAGE_PATTERN.fullmatch(image)
        reference = match.group("reference") if match else image
        if "@sha256:" in reference:
            found.setdefault(reference, []).append(service_file.relative_to(root).as_posix())
    return found


def image_references(root: Path) -> dict[str, list[str]]:
    """Return every prebuilt service image and Dockerfile base image with where it is used."""
    references: dict[str, list[str]] = {}
    for image, paths in prebuilt_service_images(root).items():
        references.setdefault(image, []).extend(paths)
    for image, paths in dockerfile_base_images(root).items():
        references.setdefault(image, []).extend(paths)
    return {ref: sorted(set(paths)) for ref, paths in sorted(references.items())}


def registry_of(reference: str) -> str:
    """Return the registry host of an image reference (docker.io when implicit)."""
    first = reference.split("/", 1)[0]
    if "/" in reference and ("." in first or ":" in first or first == "localhost"):
        return first
    return "docker.io"


def mirrored(reference: str, mirrors: dict[str, str]) -> str:
    """Rewrite a reference to read it through a configured registry mirror."""
    registry = registry_of(reference)
    mirror = mirrors.get(registry)
    if mirror is None:
        return reference
    path = reference.split("/", 1)[1] if reference.startswith(f"{registry}/") else reference
    if registry == "docker.io" and "/" not in path.split("@", 1)[0].split(":", 1)[0]:
        path = f"library/{path}"
    return f"{mirror}/{path}"


def inspect_with_buildx(reference: str, *, attempts: int = 5) -> dict:
    """Return the raw manifest (index or single image) for a reference.

    Registries rate-limit anonymous manifest reads (HTTP 429); those are retried
    with backoff. Every other failure is reported at once.
    """
    for attempt in range(1, attempts + 1):
        result = subprocess.run(
            ["docker", "buildx", "imagetools", "inspect", "--raw", reference],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if result.returncode == 0:
            return json.loads(result.stdout)
        if "429" not in result.stderr or attempt == attempts:
            raise RuntimeError(result.stderr.strip() or f"cannot inspect {reference}")
        time.sleep(15 * attempt)
    raise AssertionError("unreachable")


def manifest_platforms(manifest: dict) -> set[str]:
    """Return os/architecture pairs of a manifest list; empty for a single-image manifest."""
    platforms = set()
    for entry in manifest.get("manifests", []):
        platform = entry.get("platform") or {}
        if platform.get("os") == "unknown":
            continue  # attestation manifests
        if platform.get("os") and platform.get("architecture"):
            platforms.add(f"{platform['os']}/{platform['architecture']}")
    return platforms


def check(
    references: dict[str, list[str]],
    inspect: Inspector,
    mirrors: dict[str, str],
    required: Iterable[str] = REQUIRED_PLATFORMS,
) -> list[dict]:
    """Inspect each reference and return one result per image."""
    results = []
    for reference, paths in references.items():
        result: dict = {"reference": reference, "used_by": paths}
        try:
            platforms = manifest_platforms(inspect(mirrored(reference, mirrors)))
        except (RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            result.update(status="error", error=str(exc).splitlines()[-1] if str(exc) else "")
            results.append(result)
            continue
        missing = sorted(set(required) - platforms)
        result.update(
            platforms=sorted(platforms),
            missing=missing,
            status="ok" if not missing else "missing",
        )
        results.append(result)
    return results


def _parse_mirrors(values: list[str]) -> dict[str, str]:
    mirrors = {}
    for value in values:
        registry, sep, mirror = value.partition("=")
        if not sep or not registry or not mirror:
            raise argparse.ArgumentTypeError(f"--mirror expects REGISTRY=MIRROR, got {value!r}")
        mirrors[registry] = mirror
    return mirrors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--mirror", action="append", default=[], metavar="REGISTRY=MIRROR")
    parser.add_argument("--output", type=Path, help="Write the JSON report here")
    args = parser.parse_args(argv)

    results = check(image_references(args.root), inspect_with_buildx, _parse_mirrors(args.mirror))
    if args.output:
        args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    failed = [result for result in results if result["status"] != "ok"]
    for result in results:
        detail = (
            ", ".join(result["platforms"])
            if result["status"] == "ok"
            else result.get("error") or f"missing {', '.join(result['missing'])}"
        )
        print(f"{result['status']:>7}  {result['reference']}  ({detail})")
    if failed:
        print(f"\n{len(failed)} of {len(results)} images do not ship amd64 and arm64:")
        for result in failed:
            print(f"  {result['reference']}: used by {', '.join(result['used_by'])}")
        return 1
    print(f"\nAll {len(results)} images ship {' and '.join(REQUIRED_PLATFORMS)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
