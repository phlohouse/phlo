#!/usr/bin/env python3
"""Verify provider wheels from an installed external consumer environment.

Install workspace wheels without repository-source fallbacks and render all
services in one installed CLI batch. Docker shards keep identical image builds
together while retaining build and health evidence for every service.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Any


@dataclass(frozen=True)
class WorkspacePackage:
    """Workspace package metadata: name, path, dependencies, and entry points."""

    name: str
    path: Path
    dependencies: tuple[str, ...]
    entry_points: dict[str, dict[str, str]]


def canonicalize_name(name: str) -> str:
    """Return the canonical (lowercase, hyphen-normalized) distribution name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement: str) -> str:
    """Return the bare distribution name from a requirement string."""
    return re.split(r"[\s\[<>=!~;]", requirement, maxsplit=1)[0]


def _run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> str:
    print(f"+ {' '.join(command)}", flush=True)
    return subprocess.run(
        command, cwd=cwd, env=env, check=True, text=True, capture_output=True
    ).stdout


def workspace_packages(repo_root: Path) -> list[WorkspacePackage]:
    """Collect WorkspacePackage metadata for the root and every packages/* member."""
    paths = [
        repo_root / "pyproject.toml",
        *sorted((repo_root / "packages").glob("*/pyproject.toml")),
    ]
    packages: list[WorkspacePackage] = []
    for path in paths:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
        project = document["project"]
        packages.append(
            WorkspacePackage(
                name=project["name"],
                path=path.parent,
                dependencies=tuple(project.get("dependencies", [])),
                entry_points={
                    group: dict(entries)
                    for group, entries in project.get("entry-points", {}).items()
                },
            )
        )
    return packages


def wheel_inventory(wheelhouse: Path) -> dict[str, Path]:
    """Map canonical wheel names to paths, rejecting duplicate wheels."""
    wheels: dict[str, Path] = {}
    for wheel in wheelhouse.glob("*.whl"):
        normalized = canonicalize_name(wheel.name.split("-", maxsplit=1)[0])
        if normalized in wheels:
            raise ValueError(f"duplicate wheel for {normalized}: {wheels[normalized]} and {wheel}")
        wheels[normalized] = wheel
    return wheels


def build_wheelhouse(repo_root: Path, wheelhouse: Path) -> dict[str, Path]:
    """Build all workspace wheels with uv into ``wheelhouse`` and return the inventory."""
    wheelhouse.mkdir(parents=True, exist_ok=True)
    _run(["uv", "build", "--all-packages", "--wheel", "--out-dir", str(wheelhouse)], cwd=repo_root)
    return wheel_inventory(wheelhouse)


def clean_environment(base: Path) -> tuple[Path, Path]:
    """Create a fresh Python 3.12 venv and consumer project directory under ``base``."""
    environment = base / "environment"
    consumer = base / "consumer"
    _run(["uv", "venv", str(environment), "--python", "3.12"], cwd=base)
    consumer.mkdir()
    return environment, consumer


def executable(environment: Path, name: str) -> Path:
    """Return the platform-correct path to an executable inside the venv."""
    return (
        environment
        / ("Scripts" if os.name == "nt" else "bin")
        / (f"{name}.exe" if os.name == "nt" else name)
    )


# Strip any variable that could let the consumer import repository sources;
# everything must resolve from installed distributions.
def external_environment() -> dict[str, str]:
    """Drop PYTHONPATH and PHLO_DEV_SOURCE so imports resolve to installed wheels only."""
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment.pop("PHLO_DEV_SOURCE", None)
    return environment


def install_dependencies(
    *,
    environment: Path,
    consumer: Path,
    packages: list[WorkspacePackage],
    wheelhouse: Path,
    constraints: Path | None = None,
) -> None:
    """Install every workspace wheel plus external dependencies into the clean venv."""
    workspace_names = {canonicalize_name(package.name) for package in packages}
    requirements = sorted(
        {
            dependency
            for package in packages
            for dependency in package.dependencies
            if canonicalize_name(requirement_name(dependency)) not in workspace_names
        }
    )
    python = executable(environment, "python")
    if requirements:
        constraint_args = ["--constraint", str(constraints)] if constraints else []
        _run(
            ["uv", "pip", "install", "--python", str(python), *constraint_args, *requirements],
            cwd=consumer,
        )
    # Third-party dependencies first, from the normal index. Workspace packages
    # then install with --no-index/--no-deps so they can only come from the
    # built wheels and cannot pull a same-named package from PyPI.
    _run(
        [
            "uv",
            "pip",
            "install",
            "--python",
            str(python),
            "--no-index",
            "--no-deps",
            "--reinstall",
            "--find-links",
            str(wheelhouse),
            *(package.name for package in packages),
        ],
        cwd=consumer,
    )


def installed_distributions(environment: Path) -> dict[str, str]:
    """Map installed distribution names to install locations per the child interpreter."""
    script = """import json
from importlib.metadata import distributions
print(json.dumps({d.metadata['Name']: str(d.locate_file('')) for d in distributions() if d.metadata.get('Name')}))
"""
    result = _run([str(executable(environment, "python")), "-c", script], cwd=environment)
    # This function intentionally returns paths instead of host metadata objects: the child interpreter
    # is the authority for the clean environment.
    return json.loads(result)


def assert_installed_artifacts(
    *,
    packages: list[WorkspacePackage],
    wheelhouse: dict[str, Path],
    installed: dict[str, str],
    repo_root: Path,
) -> dict[str, list[str]]:
    """Report missing packages, missing wheels, and any editable installs leaking repo sources."""
    missing_packages = [
        package.name
        for package in packages
        if canonicalize_name(package.name) not in {canonicalize_name(x) for x in installed}
    ]
    missing_wheels = [
        package.name for package in packages if canonicalize_name(package.name) not in wheelhouse
    ]
    editable = [name for name, location in installed.items() if str(repo_root) in location]
    return {
        "missing_packages": missing_packages,
        "missing_wheels": missing_wheels,
        "editable_installs": editable,
    }


def parse_json_command(command: list[str], *, cwd: Path, env: dict[str, str]) -> Any:
    """Run a command in the clean environment and parse its stdout as JSON."""
    return json.loads(_run(command, cwd=cwd, env=env))


def parse_phlo_json_command(command: list[str], *, cwd: Path, env: dict[str, str]) -> Any:
    """Read command data from the installed CLI's versioned result envelope.

    Native documents (including the Python-loaded Compose YAML below) still use
    parse_json_command. A failed or unknown CLI contract cannot qualify artifacts.
    """
    result = parse_json_command(command, cwd=cwd, env=env)
    if (
        not isinstance(result, dict)
        or result.get("schema_version") != 1
        or result.get("status") != "success"
        or result.get("exit_code") != 0
        or result.get("errors") != []
        or "data" not in result
    ):
        raise RuntimeError(f"Invalid or unsuccessful Phlo JSON result for {command!r}")
    return result["data"]


def read_yaml(environment: Path, path: Path, *, cwd: Path, env: dict[str, str]) -> dict[str, Any]:
    """Load a YAML file via the clean environment's Python interpreter."""
    script = "import json, pathlib, yaml; print(json.dumps(yaml.safe_load(pathlib.Path(__import__('sys').argv[1]).read_text()) or {}))"
    return parse_json_command(
        [str(executable(environment, "python")), "-c", script, str(path)], cwd=cwd, env=env
    )


def files_changed(root: Path, before: set[Path]) -> list[str]:
    """Return files created under ``root`` after the snapshot ``before``, relative to it."""
    return sorted(
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.is_file() and path not in before
    )


def render_services(
    phlo: Path,
    environment: Path,
    consumer: Path,
    services: list[dict[str, Any]],
    env: dict[str, str],
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Render all services together, attributing newly created files to the whole batch."""
    _run([str(phlo), "services", "init", "--no-dev"], cwd=consumer, env=env)
    before = set(consumer.rglob("*"))
    if services:
        _run(
            [
                str(phlo),
                "services",
                "add",
                *(argument for service in services for argument in ("--service", service["name"])),
                "--no-start",
            ],
            cwd=consumer,
            env=env,
        )
    compose_path = consumer / ".phlo" / "docker-compose.yml"
    compose = (
        read_yaml(environment, compose_path, cwd=consumer, env=env) if compose_path.exists() else {}
    )
    rendered = [
        {
            "service": service["name"],
            "compose_service": (compose.get("services") or {}).get(service["name"]),
        }
        for service in services
        # An external service runs outside the stack by design: it renders no container.
        if not service.get("external")
    ]
    rendering = {"scope": "batch_service_add", "generated_files": files_changed(consumer, before)}
    return rendered, compose, rendering


def module_locations(environment: Path) -> dict[str, str]:
    """Map top-level module names to their defining file, as seen by the venv interpreter."""
    script = """import importlib.metadata as m, importlib.util, json
result = {}
for distribution in m.distributions():
    name = distribution.metadata.get('Name')
    if not name: continue
    top = (distribution.read_text('top_level.txt') or '').splitlines()
    for module in top:
        spec = importlib.util.find_spec(module)
        if spec and spec.origin: result[module] = spec.origin
print(json.dumps(result))
"""
    return json.loads(_run([str(executable(environment, "python")), "-c", script], cwd=environment))


def prepare_container_wheelhouse(wheelhouse: Path, consumer: Path) -> dict[str, str]:
    """Make the built wheels available to generated Dockerfiles, never repository sources."""
    destination = consumer / ".phlo" / "wheelhouse"
    shutil.copytree(wheelhouse, destination, dirs_exist_ok=True)
    # The generated API container runs as an unprivileged user and bind-mounts this
    # externally owned diagnostic directory. It must be writable for the health probe.
    logs = consumer / ".phlo" / "logs"
    logs.mkdir(exist_ok=True)
    logs.chmod(0o777)
    for log in logs.rglob("*"):
        if log.is_file():
            log.chmod(0o666)
    environment = external_environment()
    environment["PHLO_WHEELHOUSE"] = "installed-artifacts"
    return environment


def installed_compose_command(
    *, environment: Path, consumer: Path, env: dict[str, str]
) -> list[str]:
    """Resolve Compose through the installed wheel, including host and env layers."""
    script = """import json, pathlib, sys
from phlo.cli.commands.services.utils import prepare_api_runtime_directories
from phlo.cli.infrastructure import container_backend
from phlo.cli.infrastructure.utils import get_project_name
module_path = pathlib.Path(container_backend.__file__).resolve()
if not module_path.is_relative_to(pathlib.Path(sys.prefix).resolve()):
    raise RuntimeError("Compose builder did not resolve from the installed environment")
# Direct Compose probes bypass services start, so perform its private bind preparation.
prepare_api_runtime_directories(pathlib.Path(sys.argv[1]), ["phlo-api"])
print(json.dumps(container_backend._compose_base_cmd(
    binary="docker", phlo_dir=pathlib.Path(sys.argv[1]), project_name=get_project_name()
)))
"""
    # Isolated mode also excludes cwd/user-site imports. An import failure is a
    # failed installed artifact, never a reason to fall back to repository code.
    command = parse_json_command(
        [str(executable(environment, "python")), "-I", "-c", script, str(consumer / ".phlo")],
        cwd=consumer,
        env=env,
    )
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(token, str) for token in command)
    ):
        raise RuntimeError("Invalid installed Compose command")
    # The project's secrets are encrypted; the installed CLI decrypts them into
    # Compose's environment, as `phlo services start` does.
    return [str(executable(environment, "phlo")), "secrets", "exec", "--", *command]


def build_family(config: dict[str, Any]) -> str:
    """Return the key shared by services that build the same image the same way."""
    return json.dumps({"image": config.get("image"), "build": config["build"]}, sort_keys=True)


def buildable_dependencies(
    compose: dict[str, Any], names: list[str]
) -> list[tuple[str, dict[str, Any]]]:
    """Return the built services that ``names`` depend on, directly or not, without ``names``."""
    services = compose.get("services") or {}
    seen = set(names)
    pending = list(names)
    found = []
    while pending:
        for dependency in services[pending.pop()].get("depends_on") or ():
            if dependency in seen or dependency not in services:
                continue
            seen.add(dependency)
            pending.append(dependency)
            if services[dependency].get("build"):
                found.append((dependency, services[dependency]))
    return found


def select_buildable_services(
    compose: dict[str, Any], *, shard_index: int, shard_count: int
) -> list[tuple[str, dict[str, Any]]]:
    """Split ordered image/build families into contiguous, evenly sized shards."""
    if not 0 <= shard_index < shard_count:
        raise ValueError("docker shard index must be within docker shard count")
    families: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for name, config in (compose.get("services") or {}).items():
        if config.get("build"):
            families.setdefault(build_family(config), []).append((name, config))
    # Keep complete families together, including aliases separated in Compose.
    # Contiguous groups pair the expensive MinIO family with the small API
    # family in CI, leaving Observatory and Dagster on the second runner.
    size, extra = divmod(len(families), shard_count)
    start = shard_index * size + min(shard_index, extra)
    stop = start + size + (shard_index < extra)
    return [service for family in list(families.values())[start:stop] for service in family]


def tag_prebuilt_images(
    compose: dict[str, Any], prebuilt: list[str], *, consumer: Path, repo_root: Path
) -> frozenset[str]:
    """Use each ``SERVICE=IMAGE=CONTEXT`` image that Compose would build identically.

    An image counts only if the installed packages wrote the same build files as the
    checkout's ``CONTEXT``, which the image was built from. Any other service is built.
    """
    names = set()
    for entry in prebuilt:
        service, _, rest = entry.partition("=")
        image, _, context = rest.partition("=")
        config = (compose.get("services") or {}).get(service) or {}
        name = config.get("image")
        if not image or not context or not name:
            raise ValueError(
                f"--prebuilt-image needs a rendered SERVICE=IMAGE=CONTEXT, not {entry!r}"
            )
        if same_build_files(config.get("build"), consumer / ".phlo", repo_root / context):
            subprocess.run(["docker", "tag", image, name], check=True)
            names.add(name)
    return frozenset(names)


def same_build_files(build: Any, compose_dir: Path, source: Path) -> bool:
    """Whether a build without options of its own reads only files equal to ``source``'s."""
    if not isinstance(build, dict) or not build.keys() <= {"context", "dockerfile"}:
        return False
    context = compose_dir / str(build.get("context", "."))
    files = [path.relative_to(context) for path in context.rglob("*") if path.is_file()]
    return Path(str(build.get("dockerfile", "Dockerfile"))) in files and all(
        (source / path).is_file() and (source / path).read_bytes() == (context / path).read_bytes()
        for path in files
    )


def build_shard(
    compose: dict[str, Any],
    *,
    consumer: Path,
    environment: Path,
    shard_index: int,
    shard_count: int,
    env: dict[str, str],
    prebuilt: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Docker-compose-build this shard's buildable services and report pass/fail per service."""
    selected = select_buildable_services(compose, shard_index=shard_index, shard_count=shard_count)
    if not selected:
        return []
    command = installed_compose_command(environment=environment, consumer=consumer, env=env)

    def build(name: str, config: dict[str, Any]) -> dict[str, Any]:
        if config.get("image") in prebuilt:
            return {
                "service": name,
                "build": config["build"],
                "status": "passed",
                "detail": "built earlier in this job from identical files",
                "stdout": "",
                "stderr": "",
                "elapsed_seconds": 0.0,
            }
        started = monotonic()
        completed = subprocess.run(
            [*command, "build", name],
            cwd=consumer,
            env=env,
            text=True,
            capture_output=True,
        )
        elapsed_seconds = monotonic() - started
        return {
            "service": name,
            "build": config["build"],
            "status": "passed" if completed.returncode == 0 else "failed",
            "detail": completed.stderr[-4000:],
            "stdout": completed.stdout,
            "stderr": completed.stderr,
            "elapsed_seconds": elapsed_seconds,
        }

    # Image families build side by side; aliases of one image build in turn, so
    # they reuse the layers of the first. The health checks start dependencies
    # from other shards too, so those images build here as well instead of one
    # by one later; their own shard reports them. An image the job already built
    # from this checkout is not built again.
    dependencies = [
        (name, config)
        for name, config in buildable_dependencies(compose, [name for name, _ in selected])
        if config.get("image") not in prebuilt
    ]
    families: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for name, config in [*selected, *dependencies]:
        families.setdefault(build_family(config), []).append((name, config))
    with ThreadPoolExecutor(max_workers=4) as pool:
        built = pool.map(lambda family: [build(*service) for service in family], families.values())
        results = {entry["service"]: entry for family in built for entry in family}
    return [results[name] for name, _config in selected]


def health_shard(
    compose: dict[str, Any],
    *,
    consumer: Path,
    environment: Path,
    shard_index: int,
    shard_count: int,
    env: dict[str, str],
    built: bool = False,
) -> list[dict[str, Any]]:
    """Exercise declared container health checks without treating them as runtime acceptance.

    ``built`` says that ``build_shard`` already built every image these services start.
    """
    selected = select_buildable_services(compose, shard_index=shard_index, shard_count=shard_count)
    results = []
    command = None
    for name, config in selected:
        if not config.get("healthcheck"):
            results.append(
                {"service": name, "status": "not_applicable", "detail": "no healthcheck"}
            )
            continue
        if command is None:
            command = installed_compose_command(environment=environment, consumer=consumer, env=env)
        completed = subprocess.run(
            [
                *command,
                "up",
                # Dependencies from another shard run this checkout's code, not
                # the published image, so health evidence matches the build.
                *([] if built else ["--build"]),
                "--detach",
                "--wait",
                "--wait-timeout",
                "180",
                name,
            ],
            cwd=consumer,
            env=env,
            text=True,
            capture_output=True,
        )
        logs = subprocess.run(
            [*command, "logs", "--no-color", name],
            cwd=consumer,
            env=env,
            text=True,
            capture_output=True,
        )
        subprocess.run(
            [*command, "down", "--volumes"],
            cwd=consumer,
            env=env,
            text=True,
            capture_output=True,
        )
        results.append(
            {
                "service": name,
                "status": "passed" if completed.returncode == 0 else "failed",
                "detail": f"{completed.stderr}\n{logs.stdout}\n{logs.stderr}"[-8000:],
            }
        )
    return results


def verify(args: argparse.Namespace) -> dict[str, Any]:
    """Run the full installed-artifact verification flow and return the summary report."""
    repo_root = Path(args.repo_root).resolve()
    packages = workspace_packages(repo_root)
    temporary = Path(tempfile.mkdtemp(prefix="phlo-installed-artifacts-"))
    try:
        wheelhouse_path = temporary / "wheelhouse"
        if getattr(args, "wheelhouse", None):
            shutil.copytree(Path(args.wheelhouse).resolve(), wheelhouse_path)
            wheelhouse = wheel_inventory(wheelhouse_path)
        else:
            wheelhouse = build_wheelhouse(repo_root, wheelhouse_path)
        environment, consumer = clean_environment(temporary)
        install_dependencies(
            environment=environment,
            consumer=consumer,
            packages=packages,
            wheelhouse=wheelhouse_path,
            constraints=Path(args.constraints).resolve()
            if getattr(args, "constraints", None)
            else None,
        )
        installed = installed_distributions(environment)
        checks = assert_installed_artifacts(
            packages=packages, wheelhouse=wheelhouse, installed=installed, repo_root=repo_root
        )
        env = external_environment()
        phlo = executable(environment, "phlo")
        _run(
            [str(phlo), "init", ".", "--stack", "lake", "--template", "csv-batch", "--force"],
            cwd=consumer,
            env=env,
        )
        plugin_check = parse_phlo_json_command(
            [str(phlo), "plugin", "check", "--json"], cwd=consumer, env=env
        )
        services = parse_phlo_json_command(
            [str(phlo), "services", "list", "--all", "--json"], cwd=consumer, env=env
        )
        rendered, compose, rendering = render_services(phlo, environment, consumer, services, env)
        container_env = prepare_container_wheelhouse(temporary / "wheelhouse", consumer)
        expected_services = {entry["name"] for entry in services if not entry.get("external")}
        rendered_services = {entry["service"] for entry in rendered}
        checks["missing_services"] = sorted(expected_services - rendered_services)
        checks["duplicate_services"] = sorted(
            name for name in expected_services if sum(x["service"] == name for x in rendered) != 1
        )
        checks["repo_source_imports"] = sorted(
            module
            for module, path in module_locations(environment).items()
            if str(repo_root) in path
        )
        checks["unattributed_artifacts"] = [
            entry["service"] for entry in rendered if entry["compose_service"] is None
        ]
        images = [
            {"service": name, "image": value.get("image"), "build": value.get("build")}
            for name, value in (compose.get("services") or {}).items()
        ]
        prebuilt = tag_prebuilt_images(
            compose,
            getattr(args, "prebuilt_image", None) or [],
            consumer=consumer,
            repo_root=repo_root,
        )
        builds = (
            build_shard(
                compose,
                consumer=consumer,
                environment=environment,
                shard_index=args.docker_shard_index,
                shard_count=args.docker_shard_count,
                env=container_env,
                prebuilt=prebuilt,
            )
            if args.include_docker_builds
            else []
        )
        checks["failed_builds"] = [
            entry["service"] for entry in builds if entry["status"] != "passed"
        ]
        health = (
            health_shard(
                compose,
                consumer=consumer,
                environment=environment,
                shard_index=args.docker_shard_index,
                shard_count=args.docker_shard_count,
                env=container_env,
                built=args.include_docker_builds,
            )
            if args.include_docker_health
            else []
        )
        checks["failed_health_checks"] = [
            entry["service"] for entry in health if entry["status"] == "failed"
        ]
        return {
            "packages": [
                {
                    "name": package.name,
                    "wheel": wheelhouse.get(canonicalize_name(package.name), Path()).name,
                    "entry_points": package.entry_points,
                }
                for package in packages
            ],
            "services": services,
            "plugin_check": plugin_check,
            "rendering": rendering,
            "rendered_services": rendered,
            "images": images,
            "builds": builds,
            "health": health,
            "checks": checks,
            "acceptance": {
                "runtime": "not asserted; container health evidence is not runtime acceptance",
                "security": "not asserted; this lane does not run a pinned scanner",
            },
        }
    finally:
        if not args.keep_temp:
            shutil.rmtree(temporary, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    """Parse CLI arguments and run verification; return the process exit code."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", required=True)
    parser.add_argument("--include-docker-builds", action="store_true")
    parser.add_argument("--include-docker-health", action="store_true")
    parser.add_argument("--wheelhouse", type=Path, help="Reuse wheels built for this exact CI run")
    parser.add_argument("--constraints", type=Path, help="Lock external dependencies for CI checks")
    parser.add_argument("--docker-shard-index", type=int, default=0)
    parser.add_argument("--docker-shard-count", type=int, default=1)
    parser.add_argument(
        "--prebuilt-image",
        action="append",
        metavar="SERVICE=IMAGE=CONTEXT",
        help="Use this image, already built from the checkout's CONTEXT, when the installed "
        "packages would build the service from the same files",
    )
    parser.add_argument("--keep-temp", action="store_true")
    args = parser.parse_args(argv)
    if not 0 <= args.docker_shard_index < args.docker_shard_count:
        parser.error("docker shard index must be within docker shard count")
    report: dict[str, Any]
    try:
        report = verify(args)
    except (OSError, subprocess.CalledProcessError, ValueError, json.JSONDecodeError) as error:
        report = {"error": str(error), "checks": {"harness_error": [str(error)]}}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    checks = report["checks"]
    failed = {name: value for name, value in checks.items() if value}
    if failed:
        print(json.dumps(failed, indent=2), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
