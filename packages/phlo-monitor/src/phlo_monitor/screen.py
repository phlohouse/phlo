"""Find the program that draws ``phlo monitor``'s screen.

A released wheel carries the screen compiled for each platform under
``bin/``. An install from GitHub or a checkout does not: there the screen is
downloaded on first use, already compiled, so nobody needs Go to install or
run phlo. ``.github/workflows/monitor-screen.yml`` publishes it for every
version of the Go source on main, named by a digest of that source.

A checkout whose Go source was changed has no published screen, so it is
compiled there. That is the only case that needs Go.

``setup.py`` loads this file by its path, before phlo is installed, so it
imports the standard library alone.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

_PACKAGE = Path(__file__).parent
_SOURCE = _PACKAGE.parent.parent / "go"
# A wheel without screens names the source it was built from here.
SOURCE_DIGEST_FILE = "screen-source"

_REGISTRY = "https://ghcr.io"
_REPOSITORY = "phlohouse/phlo-monitor-screen"
_MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"
_TITLE = "org.opencontainers.image.title"
_TIMEOUT_SECONDS = 60
_CHUNK_BYTES = 1 << 20

_ARCH = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


class ScreenMissing(RuntimeError):
    """There is no screen for this machine, with what to do about it."""


class _NotPublished(ScreenMissing):
    """The registry has no screen for this source."""


def target() -> str:
    """This machine's platform, as the wheel names it: ``linux-amd64`` etc."""
    system = sys.platform
    goos = "windows" if system.startswith("win") else "darwin" if system == "darwin" else system
    arch = _ARCH.get(platform.machine().lower())
    if arch is None:
        raise ScreenMissing(f"phlo monitor has no screen for {platform.machine()} machines.")
    return f"{goos}-{arch}"


def _name() -> str:
    return "phlo-monitor.exe" if sys.platform.startswith("win") else "phlo-monitor"


def source_digest(source: Path) -> str:
    """Name the Go source by its contents, the same on every system."""
    digest = hashlib.sha256()
    for path in sorted(source.glob("*"), key=lambda path: path.name):
        if path.suffix in {".go", ".mod", ".sum"} and not path.name.endswith("_test.go"):
            # Git on Windows may have checked the files out with CRLF.
            contents = path.read_bytes().replace(b"\r\n", b"\n")
            digest.update(f"{path.name}\0{len(contents)}\0".encode())
            digest.update(contents)
    return digest.hexdigest()


def go_command(
    go: str, out: Path, ldflags: str = "", **settings: str
) -> tuple[list[str], dict[str, str]]:
    """The command that compiles the screen to ``out``, and its environment."""
    env = {**os.environ, "CGO_ENABLED": "0", **settings}
    # Go knows where it is installed. A GOROOT left by a removed version
    # manager only stops it from working.
    env.pop("GOROOT", None)
    command = [go, "build", "-trimpath", "-buildvcs=false", "-ldflags", ldflags, "-o", str(out)]
    return [*command, "."], env


def binary_path() -> Path:
    """The screen for this machine, downloading it on first use when needed."""
    platform_name = target()
    shipped = _PACKAGE / "bin" / platform_name / _name()
    if shipped.is_file():
        return shipped
    checkout = (_SOURCE / "go.mod").is_file()
    recorded = _PACKAGE / SOURCE_DIGEST_FILE
    if checkout:
        digest = source_digest(_SOURCE)
    elif recorded.is_file():
        digest = recorded.read_text(encoding="utf-8").strip()
    else:
        raise ScreenMissing(
            f"This phlo-monitor was built without its screen for {platform_name}. Reinstall phlo."
        )
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "phlo-monitor"
    cached = cache / digest[:16] / _name()
    if cached.is_file():
        return cached
    try:
        cached.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cached.parent) as temporary:
            staged = Path(temporary) / _name()
            _fetch(digest, platform_name, staged, checkout=checkout)
            staged.chmod(0o755)
            # Two commands may both fetch it; either one's file works.
            staged.replace(cached)
    except OSError as exc:
        raise ScreenMissing(f"The monitor's screen could not be saved: {exc}") from exc
    return cached


def _fetch(digest: str, platform_name: str, staged: Path, *, checkout: bool) -> None:
    try:
        _download(digest, platform_name, staged)
    except ScreenMissing as exc:
        go = shutil.which("go") if checkout else None
        if go is not None:
            _compile(go, staged)
        elif checkout and isinstance(exc, _NotPublished):
            raise ScreenMissing(
                "The monitor's Go source in this checkout differs from every published version, "
                "so its screen has to be compiled here, and Go is not installed. "
                "Install Go (https://go.dev/dl/) and run it again."
            ) from exc
        else:
            raise


def _open(url: str, token: str | None = None) -> Any:
    request = Request(url, headers={"Accept": _MANIFEST_TYPE})  # noqa: S310 # reason: https, built from the constants above
    if token is not None:
        # Blobs redirect to storage that refuses a request with a foreign token.
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    return urlopen(request, timeout=_TIMEOUT_SECONDS)  # noqa: S310 # reason: https, as above


def _download(digest: str, platform_name: str, out: Path) -> None:
    """Save the published screen of the source ``digest`` for one platform."""
    print("Downloading the monitor's screen (once per version)…", file=sys.stderr)
    base = f"{_REGISTRY}/v2/{_REPOSITORY}"
    try:
        with _open(f"{_REGISTRY}/token?scope=repository:{_REPOSITORY}:pull") as response:
            token = str(json.load(response)["token"])
        with _open(f"{base}/manifests/{digest}", token) as response:
            layers = json.load(response)["layers"]
        blobs = {layer["annotations"][_TITLE]: layer["digest"] for layer in layers}
        blob = blobs[f"{platform_name}/{_name()}"]
        seen = hashlib.sha256()
        with _open(f"{base}/blobs/{blob}", token) as response, out.open("wb") as file:
            while chunk := response.read(_CHUNK_BYTES):
                seen.update(chunk)
                file.write(chunk)
    except HTTPError as exc:
        exc.close()
        if exc.code == 404:
            raise _NotPublished(
                "The monitor's screen for this version of phlo is not published. A change that "
                "was just merged takes a few minutes; otherwise update phlo and run it again."
            ) from exc
        raise _download_failed(exc) from exc
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise _download_failed(exc) from exc
    if blob != f"sha256:{seen.hexdigest()}":
        raise ScreenMissing("The monitor's screen arrived damaged. Run phlo monitor again.")


def _download_failed(cause: Exception) -> ScreenMissing:
    return ScreenMissing(
        f"The monitor's screen could not be downloaded: {cause!r}. "
        "Check that this computer can reach ghcr.io, then run phlo monitor again."
    )


def _compile(go: str, out: Path) -> None:
    print("Compiling the monitor's screen (once per change to its source)…", file=sys.stderr)
    command, env = go_command(go, out)
    result = subprocess.run(
        command, cwd=_SOURCE, env=env, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
        raise ScreenMissing("Compiling the monitor's screen failed: " + " ".join(tail))
