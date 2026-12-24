"""Download the pinned engine for this machine from its published image.

The engine repository publishes every commit's binary for Linux, macOS and
Windows as one container image. Service images copy it with ``COPY --from``;
outside Docker phlo reads the same image over the registry's HTTP API, so the
host and the stack run one build and neither compiles Rust. Every step is
addressed by digest, starting from the one pinned in ``binary.py``: what is
written to disk is what this phlo release was tested with, or nothing.
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

import click
from phlo.cache_folders import mark_cache
from phlo.exceptions import PhloCapabilitySetupError
from phlo.logging import get_logger

logger = get_logger(__name__)

_MANIFEST_TYPES = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)
_ARCHITECTURES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
_TIMEOUT_SECONDS = 60
_CHUNK_BYTES = 1 << 20


def _failed(message: str, cause: Exception | None = None) -> PhloCapabilitySetupError:
    return PhloCapabilitySetupError(
        capability="transform",
        required=True,
        message=message,
        suggestions=[
            "Check network access to ghcr.io, then run: phlo transform install",
            "Or build the engine with Rust: phlo transform install --from-source",
            "Or set PHLO_TRANSFORM_BIN to an existing executable",
        ],
        cause=cause,
    )


def machine() -> tuple[str, str]:
    """Return this machine's operating system and architecture, as images name them."""
    name = platform.machine().lower()
    return platform.system().lower(), _ARCHITECTURES.get(name, name)


class _Registry:
    """Anonymous, digest-checked reads of one public repository."""

    def __init__(self, repository: str) -> None:
        host, _, self.name = repository.partition("/")
        self.base = f"https://{host}/v2/{self.name}"
        token_url = f"https://{host}/token?scope=repository:{self.name}:pull"
        # reason: the address is built from the pinned image name, not from input.
        with urlopen(token_url, timeout=_TIMEOUT_SECONDS) as response:  # noqa: S310
            self.token = str(json.load(response)["token"])

    def _open(self, path: str) -> Any:
        request = Request(f"{self.base}/{path}", headers={"Accept": _MANIFEST_TYPES})  # noqa: S310 # reason: https, built from the pinned image name
        # Blobs redirect to storage that refuses a request with a foreign token.
        request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        return urlopen(request, timeout=_TIMEOUT_SECONDS)  # noqa: S310 # reason: https, as above

    def manifest(self, digest: str) -> dict[str, Any]:
        with self._open(f"manifests/{digest}") as response:
            body = response.read()
        _check(digest, hashlib.sha256(body).hexdigest())
        return json.loads(body)

    def save_blob(self, digest: str, path: Path) -> None:
        seen = hashlib.sha256()
        with self._open(f"blobs/{digest}") as response, path.open("wb") as target:
            while chunk := response.read(_CHUNK_BYTES):
                seen.update(chunk)
                target.write(chunk)
        _check(digest, seen.hexdigest())


def _check(digest: str, actual: str) -> None:
    if digest != f"sha256:{actual}":
        raise _failed(f"phlo-transform engine checksum mismatch: expected {digest}, got {actual}")


def download_engine(repository: str, digest: str, executable: str, target: Path) -> Path:
    """Write this machine's engine from the image ``repository@digest`` to ``target``."""
    system, architecture = machine()
    click.echo(f"Downloading the phlo-transform engine for {system}/{architecture}...", err=True)
    try:
        registry = _Registry(repository)
        manifests = registry.manifest(digest)["manifests"]
        wanted = {"os": system, "architecture": architecture}
        found = next((item for item in manifests if wanted.items() <= item["platform"].items()), {})
        if not found:
            raise _failed(f"phlo-transform has no published engine for {system}/{architecture}")
        layers = registry.manifest(found["digest"])["layers"]
        mark_cache(target.parent)
        with tempfile.TemporaryDirectory(dir=target.parent) as temporary:
            layer = Path(temporary) / "layer"
            registry.save_blob(layers[-1]["digest"], layer)
            staged = Path(temporary) / executable
            _extract(layer, executable, staged)
            staged.chmod(0o755)
            # Two commands may both download it; either one's file is the same.
            staged.replace(target)
    except (OSError, URLError, KeyError, ValueError, tarfile.TarError) as exc:
        raise _failed(f"Could not download the phlo-transform engine: {exc}", exc) from exc
    logger.info("phlo_transform_engine_downloaded", digest=digest, path=str(target))
    return target


def _extract(layer: Path, executable: str, target: Path) -> None:
    with tarfile.open(layer) as archive:
        for member in archive:
            # A Windows image layer keeps its files under Files/.
            if member.isfile() and Path(member.name).name == executable:
                source = archive.extractfile(member)
                if source is not None:
                    with source, target.open("wb") as output:
                        shutil.copyfileobj(source, output)
                    return
    raise ValueError(f"the image has no {executable}")


__all__ = ["download_engine", "machine"]
