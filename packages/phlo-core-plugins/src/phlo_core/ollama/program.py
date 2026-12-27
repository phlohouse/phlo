"""The Ollama program: the one on this computer, or the release that phlo gets.

phlo's copy goes into a folder of the person who runs phlo, so it needs no
administrator and changes no program that is there already.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

import httpx
from phlo.capabilities.model_servers import ModelServerError, Progress
from phlo.logging import get_logger

logger = get_logger(__name__)

VERSION = "0.40.26"
# The first that holds the small models phlo recommends to the form of an answer.
OLDEST = (0, 21, 1)
_RELEASES = "https://github.com/ollama/ollama/releases/download"
_PIECE = 1024 * 1024
_NVIDIA = "lib/ollama/cuda_"


@dataclass(frozen=True)
class Release:
    """The file of one kind of computer."""

    file: str
    sha256: str
    bytes: int


RELEASES = {
    ("darwin", "any"): Release(
        "ollama-darwin.tgz",
        "9398294c675959cbe0e01aa87682dc01efd36a38d307eaa7ce1ba4bae040ab3c",
        199_141_603,
    ),
    ("linux", "x86_64"): Release(
        "ollama-linux-amd64.tar.zst",
        "af4d3fd9162092b20626fcf1c28903d45fffe4b32a58a10343121467122a802d",
        1_757_318_934,
    ),
    ("linux", "arm64"): Release(
        "ollama-linux-arm64.tar.zst",
        "9be76f2e6c315b9d60b4a4bdcf6620e91bb742ab238f0daffb71a4c8e110aaaa",
        1_822_722_683,
    ),
}


def release() -> Release | None:
    """What phlo gets for this computer, or None when it cannot."""
    machine = {"amd64": "x86_64", "aarch64": "arm64"}.get(
        platform.machine().lower(), platform.machine().lower()
    )
    return RELEASES.get((sys.platform, "any")) or RELEASES.get((sys.platform, machine))


def folder() -> Path:
    """Where phlo keeps its copy, for this person and all of their projects."""
    if sys.platform == "darwin":
        home = Path.home() / "Library" / "Application Support"
    else:
        home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return home / "phlo" / "ollama" / VERSION


def find() -> Path | None:
    """The program on this computer, when it is new enough: someone's own, or phlo's copy."""
    app = Path("Applications/Ollama.app/Contents/Resources/ollama")
    installed = shutil.which("ollama")
    places = [Path(installed)] if installed else []
    if sys.platform == "darwin":
        places += [Path("/") / app, Path.home() / app]
    for place in places:
        if place.is_file() and _version(place) >= OLDEST:
            return place
    return next((path for path in _in(folder()) if path.is_file()), None)


def _in(place: Path) -> list[Path]:
    # The Mac's file has the program at its top.
    return [place / "bin" / "ollama", place / "ollama"]


def _version(program: Path) -> tuple[int, ...]:
    try:
        said = subprocess.run(
            [program, "--version"], capture_output=True, text=True, timeout=20, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ()
    return version_of(said.stdout)


def version_of(text: str) -> tuple[int, ...]:
    """The last version in a text. Without a server, Ollama first says that there is none."""
    found = re.findall(r"(\d+)\.(\d+)\.(\d+)", text)
    return tuple(map(int, found[-1])) if found else ()


def get(progress: Progress) -> Path:
    """Get phlo's copy, unless it is there. The file has to be the one that phlo knows."""
    if there := find():
        return there
    wanted = release()
    if wanted is None:
        raise ModelServerError(
            "phlo cannot get Ollama for this kind of computer. Install it from "
            "https://ollama.com/download, open it, and try again."
        )
    target = folder()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".getting-") as work:
            archive = Path(work) / wanted.file
            _download(f"{_RELEASES}/v{VERSION}/{wanted.file}", wanted, archive, progress)
            progress("Unpacking Ollama")
            unpacked = Path(work) / "ollama"
            _unpack(archive, unpacked, nvidia=_has_nvidia())
            # What is there is a copy that someone broke, or `find` had returned it.
            shutil.rmtree(target, ignore_errors=True)
            unpacked.replace(target)
    except OSError as exc:
        raise ModelServerError(f"phlo could not save Ollama: {exc.strerror or exc}.") from exc
    if program := find():
        return program
    raise ModelServerError(f"The Ollama that phlo got does not work. It is in {target}.")


def _download(url: str, wanted: Release, archive: Path, progress: Progress) -> None:
    digest, done, said = hashlib.sha256(), 0, 0
    try:
        with (
            httpx.stream("GET", url, follow_redirects=True, timeout=60) as answer,
            archive.open("wb") as file,
        ):
            answer.raise_for_status()
            for piece in answer.iter_bytes(_PIECE):
                file.write(piece)
                digest.update(piece)
                done += len(piece)
                if (percent := done * 100 // wanted.bytes) >= said + 10:
                    said = percent - percent % 10
                    progress(f"Getting Ollama: {said}% of {wanted.bytes / 1e9:.1f} GB")
    except httpx.HTTPError as exc:
        raise ModelServerError(
            "The download of Ollama from github.com broke off. Try again, or install it from "
            "https://ollama.com/download."
        ) from exc
    if digest.hexdigest() != wanted.sha256:
        raise ModelServerError("The file from github.com is not the Ollama release phlo knows.")


def _has_nvidia() -> bool:
    return shutil.which("nvidia-smi") is not None


def _unpack(archive: Path, target: Path, *, nvidia: bool) -> None:
    def chosen(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo | None:
        # Several gigabytes that only a computer with such a card can use.
        if not nvidia and member.name.removeprefix("./").startswith(_NVIDIA):
            return None
        return tarfile.data_filter(member, path)

    with archive.open("rb") as file, tarfile.open(fileobj=_plain(file, archive), mode="r|") as tar:
        tar.extractall(target, filter=chosen)


def _plain(file: IO[bytes], archive: Path) -> Any:
    if archive.suffix == ".zst":
        import zstandard

        return zstandard.ZstdDecompressor().stream_reader(file)
    import gzip

    return gzip.GzipFile(fileobj=file)
