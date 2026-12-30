#!/usr/bin/env python3
"""Keep the installs that uv has to build between CI jobs.

uv downloads and unpacks every other package in about 4 seconds. Building takes longer:

- phlo's own packages. A fresh checkout gives their files new times, so uv builds each of
  them again, and all that makes is a file that points to the source, and metadata.
- packages that PyPI has no wheel of.

``save`` packs those installs with a digest of what each was built from. ``restore`` puts
back the ones that have not changed, and tells uv the times that the files have in this
checkout. ``uv sync`` still checks every package and builds what is missing or what it
does not recognise, so a bad copy costs time and nothing else. ``key`` names what is
installed, for the cache.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import struct
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
#: Files beside a package's source that decide what its install holds.
BUILD_INPUTS = (
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "build_backend.py",
    "README.md",
    "LICENSE",
)
#: The files whose change time uv compares, and the folder whose creation time it compares.
UV_TIMED = ("pyproject.toml", "setup.py", "setup.cfg")
UV_FOLDER = "src"


def digest(package: Path) -> str:
    """Identify what an editable install of a package is built from."""
    parts = hashlib.sha256()
    for name in BUILD_INPUTS:
        path = package / name
        parts.update(f"{name}\0{path.is_file()}\0".encode())
        if path.is_file():
            parts.update(hashlib.sha256(path.read_bytes()).digest())
    source = package / UV_FOLDER
    names = sorted(path.name for path in source.iterdir()) if source.is_dir() else []
    parts.update("\0".join(name for name in names if not name.endswith(".egg-info")).encode())
    return parts.hexdigest()


def built(root: Path) -> dict[str, dict[str, Any]]:
    """Name every package that uv builds: its folder in the workspace, if any, and a digest."""
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    packages = {}
    for package in lock["package"]:
        source = package["source"]
        if "editable" in source:
            folder = source["editable"]
            packages[package["name"]] = {"folder": folder, "digest": digest(root / folder)}
        elif "registry" in source and not package.get("wheels"):
            packages[package["name"]] = {"folder": None, "digest": package["sdist"]["hash"]}
    return packages


def cache_key(root: Path) -> str:
    """Identify what ``save`` would pack, and how."""
    parts = hashlib.sha256(Path(__file__).read_bytes())
    parts.update(json.dumps(built(root), sort_keys=True).encode())
    return parts.hexdigest()


def metadata_folder(site: Path, name: str) -> Path | None:
    """Find the metadata of an installed package."""
    found = list(site.glob(f"{name.replace('-', '_')}-*.dist-info"))
    return found[0] if len(found) == 1 else None


def recorded_files(site: Path, metadata: Path) -> list[Path]:
    """List the files that an install owns, which its RECORD names."""
    lines = (metadata / "RECORD").read_text(encoding="utf-8").splitlines()
    files = [(site / line.rsplit(",", 2)[0].strip('"')).resolve() for line in lines if line]
    return [path for path in files if path.is_file() and "__pycache__" not in path.parts]


def _seconds(nanoseconds: int) -> dict[str, int]:
    seconds, fraction = divmod(nanoseconds, 10**9)
    return {"secs_since_epoch": seconds, "nanos_since_epoch": fraction}


def created(path: Path) -> int:
    """Return when a folder was made, in nanoseconds; Python tells that from 3.15 on."""
    buffer = ctypes.create_string_buffer(256)
    at_fdcwd, statx_btime = -100, 0x800
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.statx(at_fdcwd, os.fsencode(path), 0, statx_btime, buffer):
        raise OSError(ctypes.get_errno(), "statx failed", str(path))
    # struct statx: stx_btime starts at byte 80 with 64 bits of seconds, then nanoseconds.
    seconds, fraction = struct.unpack_from("=qI", buffer, 80)
    return seconds * 10**9 + fraction


def uv_times(package: Path) -> dict[str, object]:
    """Describe a package's files the way uv does when it installs the package."""
    changed = [
        (package / name).stat().st_ctime_ns for name in UV_TIMED if (package / name).is_file()
    ]
    source = package / UV_FOLDER
    return {
        "timestamp": _seconds(max(changed)),
        "commit": None,
        "tags": None,
        "env": {},
        "directories": {UV_FOLDER: _seconds(created(source))} if source.is_dir() else {},
    }


def save(archive: Path, venv: Path, root: Path = ROOT) -> int:
    """Pack every install that uv built, and return how many."""
    site = next(venv.glob("lib/python*/site-packages"))
    installs = {}
    archive.parent.mkdir(parents=True, exist_ok=True)
    # The cache compresses it.
    with tarfile.open(archive, "w") as tar:
        for name, package in built(root).items():
            metadata = metadata_folder(site, name)
            if metadata is None:
                continue
            files = recorded_files(site, metadata)
            names = [path.relative_to(venv.resolve()).as_posix() for path in files]
            installs[name] = package | {"metadata": metadata.name, "files": names}
            for path, stored in zip(files, names, strict=True):
                tar.add(path, arcname=stored)
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as listing:
            json.dump({"venv": str(venv.resolve()), "installs": installs}, listing)
            listing.flush()
            tar.add(listing.name, arcname="manifest.json")
    return len(installs)


def restore(archive: Path, venv: Path, root: Path = ROOT) -> tuple[int, int]:
    """Put back the installs that did not change; return how many, and how many were kept."""
    with tarfile.open(archive) as tar:
        listing = tar.extractfile("manifest.json")
        assert listing is not None
        manifest = json.load(listing)
        installs = manifest["installs"]
        # Commands name the interpreter by its full path.
        if manifest["venv"] != str(venv.resolve()):
            return 0, len(installs)
        restored = 0
        site = next(venv.glob("lib/python*/site-packages"))
        now = built(root)
        for name, install in installs.items():
            if now.get(name) != {"folder": install["folder"], "digest": install["digest"]}:
                continue
            for path in install["files"]:
                tar.extract(path, venv, filter="data")
            if install["folder"] is not None:
                (site / install["metadata"] / "uv_cache.json").write_text(
                    json.dumps(uv_times(root / install["folder"])), encoding="utf-8"
                )
            restored += 1
    return restored, len(installs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("key", "save", "restore"))
    parser.add_argument("archive", type=Path, nargs="?")
    parser.add_argument("--venv", type=Path, default=ROOT / ".venv")
    args = parser.parse_args()
    if args.action == "key":
        print(cache_key(ROOT))
        return
    if args.archive is None:
        sys.exit("Name the archive.")
    if args.action == "save":
        print(f"Saved {save(args.archive, args.venv)} installs.")
        return
    restored, kept = restore(args.archive, args.venv)
    print(f"Restored {restored} of {kept} installs.")


if __name__ == "__main__":
    main()
