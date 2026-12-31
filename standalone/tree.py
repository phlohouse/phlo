"""Lay out what `phlo` packs, from a project that uv made and that ran once.

    tree.py PROJECT OUT

PROJECT has a puddle with Observatory. OUT gets:

    python/       the interpreter
    site/         the project's packages, without what a puddle never runs
    project/      what phlo downloads into a project's .phlo folder
    bin/          uv, for a machine that has none
    programs/     programs that go into a project's .venv/bin, such as ruff
    warm.py       runs once after unpacking
    *.txt, uv.lock
"""

import configparser
import hashlib
import re
import shutil
import subprocess
import sys
import tomllib
from importlib.metadata import distributions
from pathlib import Path

from pack import is_program

# Never run on a puddle: tests, headers, a second build of the same thing.
UNUSED = [
    "**/__pycache__",
    "pandas/tests",
    "numpy/**/tests",
    "pyarrow/tests",
    "numpy/tests",
    "**/*.a",
    "**/*.pyi",
    "**/*.pxd",
    "**/*.pxi",
    "**/*.pyx",
    "pip",
    "nodejs_wheel/include",
    "nodejs_wheel/share",
    "nodejs_wheel/lib/node_modules",
    "nodejs_wheel/bin/npm",
    "nodejs_wheel/bin/npx",
    "nodejs_wheel/bin/corepack",
    "pixeltable_pgserver/pginstall",
    "pixeltable_pgserver/pginstall1[0-7]",
    "pixeltable_pgserver/pginstall18/include",
    *(
        f"pixeltable_pgserver/pginstall18/bin/{name}"
        for name in ("ecpg", "pgbench", "pg_amcheck", "pg_combinebackup", "pg_createsubscriber")
    ),
    *(
        f"pixeltable_pgserver/pginstall18/bin/{name}"
        for name in ("pg_receivewal", "pg_recvlogical", "pg_rewind", "pg_upgrade", "pg_waldump")
    ),
    "pixeltable_pgserver/pginstall18/bin/pg_verifybackup",
    "pyarrow/include",
    "pyarrow/src",
    "pyarrow/libarrow_flight*",
    "pyarrow/_flight*",
    "pyarrow/libarrow_python_flight*",
    "zstandard/_cffi*",
    "numpy/_core/include",
    "numpy/_core/lib",
]
PYTHON_UNUSED = [
    "include",
    "share",
    "lib/*.so*",
    "lib/*.dylib",
    "lib/*.tbd*",
    "lib/*.a",
    "lib/pkgconfig",
    "lib/tcl*",
    "lib/tk*",
    "lib/itcl*",
    "lib/thread*",
    "lib/python3.*/site-packages",
    "lib/python3.*/test",
    "lib/python3.*/idlelib",
    "lib/python3.*/tkinter",
    "lib/python3.*/turtledemo",
    "lib/python3.*/ensurepip",
    "lib/python3.*/config-*",
    "lib/python3.*/lib-dynload/_tkinter*",
    "lib/python3.*/**/__pycache__",
]


def drop(folder: Path, patterns: list[str]) -> None:
    for pattern in patterns:
        for path in list(folder.glob(pattern)):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)


def strip(folder: Path) -> None:
    """Take debug symbols out of the libraries. Python's own program breaks when stripped."""
    for path in folder.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        # An extension of DuckDB has its signature at its end.
        if (
            not is_program(path)
            or path.suffix == ".duckdb_extension"
            or path.name.startswith("python3")
        ):
            continue
        if sys.platform != "darwin":
            subprocess.run(["strip", "--strip-unneeded", path], stderr=subprocess.DEVNULL)
        elif path.name != "node":  # Node keeps the signature that lets it compile JavaScript.
            subprocess.run(["strip", "-x", path], stderr=subprocess.DEVNULL)
            # A Mac runs nothing whose signature no longer fits.
            subprocess.run(["codesign", "--force", "--sign", "-", path], check=True)


def share(folder: Path) -> None:
    """Make links of libraries that a wheel carries several times under other names."""
    libraries = [path for kind in ("*.so*", "*.dylib") for path in folder.rglob(kind)]
    for parent in {path.parent for path in libraries}:
        seen: dict[bytes, Path] = {}
        beside = [path for path in libraries if path.parent == parent]
        for path in sorted(beside, key=lambda p: (-len(p.name), p.name)):
            if path.is_file() and not path.is_symlink():
                first = seen.setdefault(hashlib.sha256(path.read_bytes()).digest(), path)
                if first is not path:
                    path.unlink()
                    path.symlink_to(first.name)


def console_scripts(site: Path) -> list[str]:
    lines = []
    for item in distributions(path=[str(site)]):
        parser = configparser.ConfigParser(delimiters=("=",))
        parser.optionxform = lambda optionstr: optionstr
        parser.read_string(item.read_text("entry_points.txt") or "")
        if parser.has_section("console_scripts"):
            for name, target in parser["console_scripts"].items():
                module, function = re.sub(r"\s|\[.*\]", "", target).split(":")
                lines.append(f"{name} {module} {function}")
    return sorted(lines)


def main(project: Path, out: Path) -> None:
    python = (project / ".venv/bin/python").resolve().parents[1]
    site = next((project / ".venv/lib").glob("python3.*/site-packages"))
    shutil.copytree(python, out / "python", symlinks=True)
    drop(out / "python", PYTHON_UNUSED)
    for path in (out / "python/bin").iterdir():
        if not re.fullmatch(r"python3?(\.\d+)?", path.name):
            path.unlink()
    shutil.copytree(site, out / "site", symlinks=True)
    scripts = console_scripts(out / "site")
    drop(out / "site", UNUSED)
    for name in ("_virtualenv.py", "_virtualenv.pth"):
        (out / "site" / name).unlink(missing_ok=True)

    engine = next((project / ".phlo/bin").glob("phlo-transform-*"))
    (out / "project/bin").mkdir(parents=True)
    shutil.copy(engine, out / "project/bin")
    source = project / ".phlo/duckdb/extensions"
    shutil.copytree(source, out / "project/duckdb/extensions")
    # DuckDB downloads this one when the first file is loaded.
    install = "import duckdb, sys\nduckdb.connect(config={'extension_directory': sys.argv[1]}).execute('INSTALL parquet')"
    extensions = out / "project/duckdb/extensions"
    subprocess.run([project / ".venv/bin/python", "-c", install, extensions], check=True)
    strip(out / "python")
    share(out / "site")
    strip(out / "site")
    strip(out / "project")

    (out / "bin").mkdir()
    for name in ("uv", "uvx"):
        shutil.copy(shutil.which(name) or sys.exit(f"{name} is not on PATH"), out / "bin")
    (out / "programs").mkdir()
    for path in (project / ".venv/bin").iterdir():
        if not path.is_symlink() and is_program(path):
            shutil.copy(path, out / "programs")
    settings = tomllib.loads((project / "pyproject.toml").read_text())
    asked = [spec for spec in settings["project"]["dependencies"] if not spec.startswith("phlo[")]
    (out / "requires.txt").write_text("\n".join(asked))
    text = (project / "pyproject.toml").read_text()
    sources = text.partition("[tool.uv.sources]")
    (out / "sources.txt").write_text(sources[1] + sources[2].partition("\n[")[0].rstrip())
    shutil.copy(project / "uv.lock", out / "uv.lock")
    (out / "scripts.txt").write_text("\n".join(scripts))
    version = subprocess.check_output([python / "bin/python3", "-V"], text=True).split()[1]
    (out / "python.txt").write_text(version)
    shutil.copy(Path(__file__).with_name("warm.py"), out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
