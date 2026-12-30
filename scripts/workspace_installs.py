#!/usr/bin/env python3
"""Keep the installs of phlo's own packages between CI jobs.

uv builds each package of the workspace again in every job, because a fresh
checkout gives its files new times. That takes about 15 seconds, and all it makes is a
file that points to the package's source and the package's metadata.

``save`` packs those files with a digest of what each was built from. ``restore`` puts
back the ones whose package has not changed, and tells uv the times that the files have
in this checkout. ``uv sync`` still checks every package and builds what is missing or
what it does not recognise, so a bad copy costs time and nothing else.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlparse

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


def installed(site: Path, root: Path) -> dict[str, Path]:
    """Map the metadata folder of each editable install to its package in the workspace."""
    found = {}
    for record in sorted(site.glob("*.dist-info/direct_url.json")):
        origin = json.loads(record.read_text(encoding="utf-8"))
        if not origin.get("dir_info", {}).get("editable"):
            continue
        package = Path(unquote(urlparse(origin["url"]).path))
        if package == root or root in package.parents:
            found[record.parent.name] = package
    return found


def recorded_files(site: Path, metadata: str) -> list[Path]:
    """List the files that an install owns, which its RECORD names."""
    lines = (site / metadata / "RECORD").read_text(encoding="utf-8").splitlines()
    files = [(site / line.rsplit(",", 2)[0].strip('"')).resolve() for line in lines if line]
    return [path for path in files if path.is_file() and "__pycache__" not in path.parts]


def _seconds(moment: str) -> dict[str, int]:
    seconds, _, fraction = moment.partition(".")
    return {
        "secs_since_epoch": int(seconds),
        "nanos_since_epoch": int(fraction[:9].ljust(9, "0") or 0),
    }


def uv_times(package: Path) -> dict[str, object]:
    """Describe a package's files the way uv does when it installs the package."""
    changed = [
        subprocess.check_output(["stat", "-c", "%.9Z", package / name], text=True).strip()
        for name in UV_TIMED
        if (package / name).is_file()
    ]
    times: dict[str, object] = {
        "timestamp": max((_seconds(moment) for moment in changed), key=lambda m: tuple(m.values())),
        "commit": None,
        "tags": None,
        "env": {},
        "directories": {},
    }
    source = package / UV_FOLDER
    if source.is_dir():
        created = subprocess.check_output(["stat", "-c", "%.9W", source], text=True).strip()
        times["directories"] = {UV_FOLDER: _seconds(created)}
    return times


def save(archive: Path, venv: Path, root: Path = ROOT) -> int:
    """Pack every editable install, and return how many."""
    site = next(venv.glob("lib/python*/site-packages"))
    manifest = {}
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz") as tar:
        for metadata, package in installed(site, root).items():
            files = recorded_files(site, metadata)
            manifest[metadata] = {
                "package": package.relative_to(root).as_posix(),
                "digest": digest(package),
                "files": [path.relative_to(venv.resolve()).as_posix() for path in files],
            }
            for path in files:
                tar.add(path, arcname=path.relative_to(venv.resolve()).as_posix())
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as listing:
            json.dump({"venv": str(venv.resolve()), "installs": manifest}, listing)
            listing.flush()
            tar.add(listing.name, arcname="manifest.json")
    return len(manifest)


def restore(archive: Path, venv: Path, root: Path = ROOT) -> tuple[int, int]:
    """Put back the installs of unchanged packages; return how many, and how many were kept."""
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
        for metadata, install in installs.items():
            package = root / install["package"]
            if not package.is_dir() or digest(package) != install["digest"]:
                continue
            for name in install["files"]:
                tar.extract(name, venv, filter="data")
            (site / metadata / "uv_cache.json").write_text(
                json.dumps(uv_times(package)), encoding="utf-8"
            )
            restored += 1
    return restored, len(installs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("save", "restore"))
    parser.add_argument("archive", type=Path)
    parser.add_argument("--venv", type=Path, default=ROOT / ".venv")
    args = parser.parse_args()
    if args.action == "save":
        print(f"Saved the installs of {save(args.archive, args.venv)} packages.")
        return
    restored, kept = restore(args.archive, args.venv)
    print(f"Restored the installs of {restored} of {kept} packages.")


if __name__ == "__main__":
    main()
