"""Lay out what `phlo` packs for a Linux machine or a Mac. Both work on Linux.

    tree.py PROJECT TARGET OUT

PROJECT is a puddle with Observatory that uv made on this machine and that ran once. TARGET is
linux-x86_64 or macos-arm64. OUT gets:

    python/       the interpreter
    site/         the project's packages, without what a puddle never runs
    project/      what phlo downloads into a project's .phlo folder
    bin/          uv, for a machine that has none
    activate/     what a shell reads to use a project's .venv, with @VENV@ for its path
    programs/     programs that go into a project's .venv/bin, such as ruff
    licenses/     licenses of what is not in site/ or python/
    warm.py       runs once after unpacking
    *.txt, uv.lock
"""

import configparser
import gzip
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from importlib.metadata import distributions
from pathlib import Path

from pack import is_program


@dataclass(frozen=True)
class Target:
    python: str  # as uv calls the interpreter's platform
    wheels: str  # as uv calls the oldest system that the packages have to run on
    duckdb: str
    engine: tuple[str, str]


TARGETS = {
    "linux-x86_64": Target(
        "linux-x86_64-gnu", "x86_64-manylinux_2_28", "linux_amd64", ("linux", "amd64")
    ),
    "macos-arm64": Target(
        "macos-aarch64-none", "aarch64-apple-darwin", "osx_arm64", ("darwin", "arm64")
    ),
}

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
    "setuptools/*.exe",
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
    """Take debug symbols out of Linux libraries. Python's own program breaks when stripped, and a
    Mac runs nothing whose signature no longer fits."""
    for path in folder.rglob("*"):
        if path.is_symlink() or not path.is_file() or path.name.startswith("python3"):
            continue
        with path.open("rb") as file:
            linux = file.read(4) == b"\x7fELF"
        # An extension of DuckDB has its signature at its end.
        if linux and path.suffix != ".duckdb_extension":
            subprocess.run(["strip", "--strip-unneeded", path], stderr=subprocess.DEVNULL)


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


def uv(*arguments: str | Path) -> str:
    return subprocess.check_output(["uv", *arguments], text=True)


def packages(project: Path, target: Target, out: Path) -> None:
    """The project's packages into out/site, and their programs into out/programs."""
    python = project / ".venv/bin/python"
    install = ("pip", "install", "--quiet", "--no-deps", "--only-binary", ":all:", "--link-mode")
    install += ("copy", "--python", python, "--python-platform", target.wheels, "--prefix")
    with tempfile.TemporaryDirectory() as folder:
        here = Path(folder)
        locked = uv(
            *("export", "--project", project, "--frozen", "--all-groups", "--no-hashes"),
            *("--no-emit-project", "--no-annotate", "--quiet"),
        ).splitlines()
        wheels = here / "wheels.txt"
        wheels.write_text("\n".join(line for line in locked if " @ git+" not in line))
        uv(*install, here / "all", "--requirement", wheels)
        site = next((here / "all/lib").glob("python3.*/site-packages"))
        # What comes from Git has no wheel to download. uv built it for the project.
        for item in distributions(
            path=[str(next((project / ".venv/lib").glob("*/site-packages")))]
        ):
            if '"vcs_info"' not in (item.read_text("direct_url.json") or ""):
                continue
            files = [name for name in item.files or [] if ".." not in name.parts]
            if any(is_program(Path(str(name.locate()))) for name in files):
                sys.exit(f"{item.name} has programs for this machine in it")
            for name in files:
                (site / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(str(name.locate()), site / name)
        shutil.copytree(site, out / "site", symlinks=True)
        (out / "programs").mkdir()
        for path in (here / "all/bin").iterdir():
            if is_program(path):
                shutil.copy(path, out / "programs")

        version = uv("--version").split()[1]
        uv(*install, here / "uv", f"uv=={version}")
        (out / "bin").mkdir()
        for name in ("uv", "uvx"):
            shutil.copy(here / "uv/bin" / name, out / "bin")
        licenses = next((here / "uv/lib").glob("*/site-packages/uv-*.dist-info/licenses"))
        shutil.copytree(licenses, out / "licenses/uv")


def activation(project: Path, out: Path) -> None:
    """The scripts that uv puts into an environment, for bash, zsh, fish and other shells."""
    with tempfile.TemporaryDirectory() as folder:
        env = Path(folder).resolve() / ".venv"
        uv("venv", "--quiet", "--no-project", "--python", project / ".venv/bin/python", env)
        out.mkdir()
        for path in (env / "bin").glob("activate*"):
            if path.suffix != ".bat":
                (out / path.name).write_text(path.read_text().replace(str(env), "@VENV@"))


ENGINE = """
import sys
from pathlib import Path
from phlo_transform import binary, engine_download

binary.machine = engine_download.machine = lambda: tuple(sys.argv[2:])
binary.install_binary(Path(sys.argv[1]))
"""


def engines(project: Path, target: Target, out: Path) -> None:
    """The SQL engine and DuckDB's extensions, which phlo downloads into a project."""
    with tempfile.TemporaryDirectory() as folder:
        python = project / ".venv/bin/python"
        subprocess.run([python, "-c", ENGINE, folder, *target.engine], cwd=project, check=True)
        (out / "bin").mkdir(parents=True)
        shutil.copy(next(Path(folder).glob(".phlo/bin/phlo-transform-*")), out / "bin")
    used = next((project / ".phlo/duckdb/extensions").glob("v*/*"))
    names = {path.name for path in used.glob("*.duckdb_extension")}
    # DuckDB downloads this one when the first file is loaded.
    names.add("parquet.duckdb_extension")
    into = out / "duckdb/extensions" / used.parent.name / target.duckdb
    into.mkdir(parents=True)
    for name in sorted(names):
        # DuckDB checks the signature of each one that it loads.
        address = f"https://extensions.duckdb.org/{used.parent.name}/{target.duckdb}/{name}.gz"
        packed = subprocess.check_output(["curl", "-fsSL", "--retry", "3", address])
        (into / name).write_bytes(gzip.decompress(packed))


def main(project: Path, target: Target, out: Path) -> None:
    python = project / ".venv/bin/python"
    version = subprocess.check_output([python, "-V"], text=True).split()[1]
    with tempfile.TemporaryDirectory() as folder:
        name = f"cpython-{version}-{target.python}"
        uv("python", "install", "--quiet", "--no-bin", "--install-dir", folder, name)
        shutil.copytree(Path(folder) / name, out / "python", symlinks=True)
        # uv writes the folder that it installed into in here, which is another one each time.
        for path in (out / "python").glob("lib/python3.*/_sysconfigdata_*.py"):
            path.write_text(path.read_text().replace(str(Path(folder) / name), "/install"))
    drop(out / "python", PYTHON_UNUSED)
    for path in (out / "python/bin").iterdir():
        if not re.fullmatch(r"python3?(\.\d+)?", path.name):
            path.unlink()
    packages(project, target, out)
    activation(project, out / "activate")
    scripts = console_scripts(out / "site")
    drop(out / "site", UNUSED)
    # The released phlo-monitor has its screen for every system.
    for path in (out / "site/phlo_monitor/bin").glob("*"):
        if path.name != "-".join(target.engine):
            shutil.rmtree(path)
    engines(project, target, out / "project")
    share(out / "site")
    strip(out)

    settings = tomllib.loads((project / "pyproject.toml").read_text())
    asked = [spec for spec in settings["project"]["dependencies"] if not spec.startswith("phlo[")]
    (out / "requires.txt").write_text("\n".join(asked))
    text = (project / "pyproject.toml").read_text()
    sources = text.partition("[tool.uv.sources]")
    (out / "sources.txt").write_text(sources[1] + sources[2].partition("\n[")[0].rstrip())
    shutil.copy(project / "uv.lock", out / "uv.lock")
    (out / "scripts.txt").write_text("\n".join(scripts))
    (out / "python.txt").write_text(version)
    shutil.copy(Path(__file__).with_name("warm.py"), out)


if __name__ == "__main__":
    source, wanted, folder = sys.argv[1:]
    main(Path(source).resolve(), TARGETS[wanted], Path(folder).resolve())
