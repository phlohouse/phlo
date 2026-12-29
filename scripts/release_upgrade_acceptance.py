"""In-place `phlo upgrade` acceptance: previous release to the candidate, and back.

A fresh project is created with the previous release exactly as a user has it
(packages from PyPI, its published images), loaded with data, and upgraded with
the candidate's own `phlo upgrade plan` and `apply`, the documented path for a
release that predates the command. The upgraded stack must run the candidate's
packages and images and accept new writes; `phlo upgrade rollback`, run from
the upgraded project, must then return the previous packages, images and data.

The candidate's wheels are offered to uv as a local find-links directory. A
rehearsal candidate usually carries the same version numbers as the previous
release, so each wheel is repacked with a ``+candidate`` local version and its
first-party image references (the images this release builds) pinned to the BOM
digests. Only that metadata and
those references change; every other file keeps the BOM's bytes.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import zipfile
from dataclasses import replace
from pathlib import Path

import release_candidate_bom as bom_module
import release_golden_path as golden

LOCAL_VERSION = "candidate"
FIRST_PARTITION = "2025-01-15"
SECOND_PARTITION = "2025-01-16"
ROWS_PER_PARTITION = 2
TABLE = "raw.events"
_IMAGE_REFERENCE = re.compile(
    rb"(?P<name>ghcr\.io/phlohouse/[a-z0-9][a-z0-9._/-]*):(?P<tag>[A-Za-z0-9_][A-Za-z0-9._-]*)"
    rb"(?P<digest>@sha256:[0-9a-f]{64})?"
)


def _record_hash(data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
    return "sha256=" + digest.decode()


def _pin_images(data: bytes, images: dict[str, str]) -> tuple[bytes, int]:
    pinned = 0

    def replace_reference(match: re.Match[bytes]) -> bytes:
        nonlocal pinned
        digest = images.get(match["name"].decode())
        if match["digest"] or digest is None:
            return match[0]
        pinned += 1
        return match[0] + b"@" + digest.encode()

    return _IMAGE_REFERENCE.sub(replace_reference, data), pinned


def repack_wheel(wheel: Path, output: Path, images: dict[str, str]) -> tuple[str, str, int]:
    """Write ``wheel`` with a ``+candidate`` version and digest-pinned image references.

    Returns the distribution name, its new version and how many image
    references were pinned.
    """
    with zipfile.ZipFile(wheel) as source:
        entries = [(info, source.read(info)) for info in source.infolist()]
    dist_info = next(
        info.filename.split("/", 1)[0]
        for info, _ in entries
        if info.filename.split("/", 1)[0].endswith(".dist-info")
    )
    name, version = dist_info.removesuffix(".dist-info").rsplit("-", 1)
    new_version = f"{version}+{LOCAL_VERSION}"
    new_dist_info = f"{name}-{new_version}.dist-info"
    target = output / wheel.name.replace(f"-{version}-", f"-{new_version}-", 1)
    records: list[str] = []
    pinned = 0
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as sink:
        for info, data in entries:
            path = info.filename
            if path.startswith(f"{dist_info}/"):
                path = new_dist_info + path[len(dist_info) :]
            if path == f"{new_dist_info}/RECORD":
                continue
            if path == f"{new_dist_info}/METADATA":
                updated = data.replace(
                    f"\nVersion: {version}\n".encode(), f"\nVersion: {new_version}\n".encode(), 1
                )
                if updated == data:
                    raise golden.CandidateError(f"{wheel.name} has no Version field to rewrite")
                data = updated
            elif path.endswith((".yaml", ".yml")):
                data, count = _pin_images(data, images)
                pinned += count
            copy = zipfile.ZipInfo(path, date_time=info.date_time)
            copy.external_attr = info.external_attr
            copy.compress_type = zipfile.ZIP_DEFLATED
            sink.writestr(copy, data)
            records.append(f"{path},{_record_hash(data)},{len(data)}")
        records.append(f"{new_dist_info}/RECORD,,")
        sink.writestr(f"{new_dist_info}/RECORD", "\n".join(records) + "\n")
    return name.replace("_", "-").lower(), new_version, pinned


def candidate_links(config: golden.RunConfig, directory: Path) -> dict[str, object]:
    """Repack every candidate wheel into a find-links directory."""
    bom = config.bom
    assert bom is not None
    # Only the images this release builds are new; provider images, Phlo's
    # own MinIO image included, are already published under their tags.
    images = {
        str(artifact["name"]): str(artifact["digest"])
        for artifact in golden.bom_artifacts(bom, bom_module.KIND_FIRST_PARTY_IMAGE)
    }
    directory.mkdir(parents=True)
    versions: dict[str, str] = {}
    pinned = 0
    staged = {bom_module.file_sha256(path): path for path in config.wheelhouse.glob("*.whl")}
    for artifact in golden.bom_artifacts(bom, bom_module.KIND_WHEEL):
        wheel = staged.get(str(artifact["digest"]))
        if wheel is None:
            raise golden.CandidateError(f"wheel {artifact['name']} is not staged with the BOM")
        name, version, count = repack_wheel(wheel, directory, images)
        versions[name] = version
        pinned += count
    if "phlo" not in versions or not pinned:
        raise golden.CandidateError("candidate wheels hold no phlo package or no image to pin")
    return {"versions": versions, "pinned_image_references": pinned}


def _env(**extra: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    env.update(extra)
    return env


def _run(args: list[str], cwd: Path, env: dict[str, str]) -> str:
    print(f"+ {' '.join(args)}", flush=True)
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
    if result.returncode != 0:
        print(result.stdout[-6000:], result.stderr[-6000:], sep="\n", flush=True)
        raise golden.CandidateError(f"{' '.join(args[:6])} exited {result.returncode}")
    return result.stdout


def _envelope(args: list[str], cwd: Path, env: dict[str, str]) -> dict:
    output = _run(args, cwd, env)
    # The envelope is indented JSON; anything printed before it is progress.
    lines = output.splitlines()
    start = max((i for i, line in enumerate(lines) if line == "{"), default=None)
    if start is None:
        raise golden.CandidateError(f"{' '.join(args[:7])} printed no JSON result")
    return json.loads("\n".join(lines[start:]))


def _json(args: list[str], cwd: Path, env: dict[str, str], status: str) -> dict:
    payload = _envelope(args, cwd, env)
    if payload.get("status") != status:
        # The envelope names what blocked it (plan blockers, errors).
        print(json.dumps(payload, indent=2)[-6000:], flush=True)
        raise golden.CandidateError(f"{' '.join(args[:7])} reported {payload.get('status')!r}")
    return payload.get("data") or {}


# Steps a plan may ask the operator to take before it can proceed, and the
# command the operator runs for each, with the release the project has now.
# Each step runs with the target release, which records the files it rewrites
# so the upgrade still treats them as generated output.
OPERATOR_STEPS = {
    "phlo minio migrate-image": ["minio", "migrate-image", "--apply"],
}


def _plan(args: list[str], project: Path, env: dict[str, str]) -> dict:
    """Plan the upgrade, taking each operator step a blocked plan names, as users do."""
    payload = _envelope(args, project, env)
    if payload.get("status") == "blocked":
        blockers = (payload.get("data") or {}).get("blockers") or []
        steps = [
            command
            for blocker in blockers
            for prefix, command in OPERATOR_STEPS.items()
            if str(blocker).startswith(prefix)
        ]
        if len(steps) == len(blockers):
            target_phlo = args[: args.index("upgrade")]
            for command in steps:
                _run([*target_phlo, *command], project, env)
            payload = _envelope(args, project, env)
    if payload.get("status") != "planned":
        print(json.dumps(payload, indent=2)[-6000:], flush=True)
        raise golden.CandidateError(f"{' '.join(args[:7])} reported {payload.get('status')!r}")
    return payload.get("data") or {}


def _containers(project: Path) -> dict[str, tuple[str, str]]:
    """Return each running project service's image name and the image ID it runs."""
    ids = subprocess.run(
        ["docker", "ps", "-q", "--filter", "label=com.docker.compose.project.working_dir"],
        check=True,
        text=True,
        capture_output=True,
    ).stdout.split()
    if not ids:
        return {}
    details = json.loads(
        subprocess.run(
            ["docker", "inspect", *ids], check=True, text=True, capture_output=True
        ).stdout
    )
    services = {}
    for container in details:
        labels = container["Config"]["Labels"]
        working_dir = labels["com.docker.compose.project.working_dir"]
        if Path(working_dir).resolve().is_relative_to(project.resolve()):
            name = bom_module.parse_image_reference(container["Config"]["Image"])[0]
            services[labels["com.docker.compose.service"]] = (name, container["Image"])
    return dict(sorted(services.items()))


def _image_id(reference: str) -> str:
    return subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", reference],
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()


def _rows(project: Path, env: dict[str, str]) -> int:
    container = subprocess.run(
        [
            "docker",
            "ps",
            "-q",
            "--filter",
            "label=com.docker.compose.service=trino",
            "--filter",
            f"label=com.docker.compose.project.working_dir={_working_dir(project)}",
        ],
        check=True,
        text=True,
        capture_output=True,
    ).stdout.split()
    output = _run(
        [
            "docker",
            "exec",
            container[0],
            "trino",
            "--output-format",
            "CSV_UNQUOTED",
            "--execute",
            f"SELECT count(*) FROM iceberg.{TABLE}",
        ],
        project,
        env,
    )
    return int(output.strip().splitlines()[-1])


def _working_dir(project: Path) -> str:
    output = subprocess.run(
        [
            "docker",
            "ps",
            "--filter",
            "label=com.docker.compose.service=trino",
            "--format",
            '{{.Label "com.docker.compose.project.working_dir"}}',
        ],
        check=True,
        text=True,
        capture_output=True,
    ).stdout.split()
    for working_dir in output:
        if Path(working_dir).resolve().is_relative_to(project.resolve()):
            return working_dir
    raise golden.CandidateError("the project's trino service is not running")


def _installed(project: Path, env: dict[str, str]) -> str:
    return _run(
        [
            "uv",
            "run",
            "--frozen",
            "--no-sync",
            "python",
            "-c",
            "import importlib.metadata as m; print(m.version('phlo'))",
        ],
        project,
        env,
    ).strip()


def _materialize(project: Path, env: dict[str, str], partition: str) -> None:
    # Releases before 0.21 keep the code in workflows/ and call the command differently.
    command = "materialize" if (project / "workflows").is_dir() else "run"
    _run(
        [
            "uv",
            "run",
            "--frozen",
            "--no-sync",
            "phlo",
            command,
            "dlt_events",
            "--partition",
            partition,
        ],
        project,
        env,
    )


def _expect_rows(project: Path, env: dict[str, str], expected: int, when: str) -> int:
    count = _rows(project, env)
    if count != expected:
        raise golden.CandidateError(f"{TABLE} has {count} rows {when}, expected {expected}")
    return count


def _built(running: dict[str, tuple[str, str]], built: dict[str, str]) -> dict[str, str]:
    """Return the image ID of each running service whose image this release builds."""
    return {service: image for service, (name, image) in running.items() if name in built}


def release_constraints(text: str, pins: dict[str, str]) -> tuple[str, list[str]]:
    """Return the scaffold with service plugins added, and constraints for its release.

    Older releases scaffold bare names such as ``"phlo-dlt"``. Their users locked
    the release they installed and kept the names unpinned (``phlo upgrade``
    refuses a pinned phlo), so the constraints only shape the first lock.
    """
    lines = []
    constraints = []
    for line in text.splitlines(keepends=True):
        match = re.fullmatch(r'(\s*)"([A-Za-z0-9_.-]+)(\[[^\]]*\])?",(\s*)', line)
        if match is not None:
            indent, name, extras, rest = match.groups()
            if name == "phlo" and not extras:
                line = f'{indent}"phlo[defaults]",{rest}'
            if name in pins:
                constraints.append(f"{name}=={pins[name]}")
        lines.append(line)
    return "".join(lines), constraints


def with_constraints(text: str, constraints: list[str]) -> str:
    """Add ``constraint-dependencies`` to the scaffold's ``[tool.uv]`` table.

    A scaffold that already sets constraints keeps them, with these appended.
    """
    if not constraints:
        return text
    existing = re.search(
        r"^constraint-dependencies\s*=\s*\[(?P<items>[^\]]*)\][ \t]*$", text, flags=re.MULTILINE
    )
    if existing is not None:
        items = [item.strip() for item in existing["items"].split(",") if item.strip()]
        merged = items + [json.dumps(c) for c in constraints if json.dumps(c) not in items]
        line = f"constraint-dependencies = [{', '.join(merged)}]"
        return text[: existing.start()] + line + text[existing.end() :]
    if "constraint-dependencies" in text:
        raise golden.CandidateError("the previous scaffold sets uv constraints phlo cannot read")
    line = f"constraint-dependencies = [{', '.join(json.dumps(c) for c in constraints)}]\n"
    if re.search(r"^\[tool\.uv\][ \t]*$", text, flags=re.MULTILINE):
        return re.sub(
            r"^\[tool\.uv\]\s*$\n?",
            lambda m: f"[tool.uv]\n{line}",
            text,
            count=1,
            flags=re.MULTILINE,
        )
    return f"{text.rstrip()}\n\n[tool.uv]\n{line}"


def _lake_options(version: str) -> list[str]:
    """What makes ``phlo init`` of release ``version`` create a lake.

    Through 0.20 a lake was the default and the stacks had other names.
    """
    major, minor = (int(part) for part in version.split(".")[:2])
    return ["--stack", "lake"] if (major, minor) >= (0, 21) else []


def create_previous_project(
    project: Path,
    previous_version: str,
    env: dict[str, str],
    pins: dict[str, str] | None = None,
) -> None:
    """Create and start a lakehouse with the previous release, as its users did."""
    tools = project.parent / "previous-cli"
    _run(["uv", "venv", "-q", "--python", "3.12", str(tools)], project.parent, env)
    _run(
        [
            "uv",
            "pip",
            "install",
            "-q",
            "--python",
            str(golden.venv_executable(tools, "python")),
            f"phlo[defaults]=={previous_version}",
        ],
        project.parent,
        env,
    )
    _run(
        [
            str(golden.venv_executable(tools, "phlo")),
            "init",
            project.name,
            *_lake_options(previous_version),
            "--template",
            "csv-batch",
        ],
        project.parent,
        env,
    )
    golden.remove_tree(tools)
    pyproject = project / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    # Some releases scaffold plain, unpinned "phlo"; their users add the
    # service plugins and lock the release they installed.
    text, constraints = release_constraints(text, {"phlo": previous_version, **(pins or {})})
    pyproject.write_text(with_constraints(text, constraints), encoding="utf-8")
    _run(["uv", "lock", "-q"], project, env)
    pyproject.write_text(text, encoding="utf-8")
    _run(["uv", "sync", "-q", "--frozen"], project, env)
    if _installed(project, env) != previous_version:
        raise golden.CandidateError("the previous project did not install the previous release")
    _run(["uv", "run", "--frozen", "--no-sync", "phlo", "services", "init"], project, env)
    _run(["uv", "run", "--frozen", "--no-sync", "phlo", "services", "start"], project, env)


def run_lakehouse_upgrade(
    config: golden.RunConfig, *, previous_bom: Path | None
) -> tuple[dict, list]:
    """Upgrade a previous-release lakehouse to the candidate in place, then roll it back."""
    if previous_bom is None:
        raise golden.CandidateError("Lakehouse upgrade acceptance requires the previous BOM")
    assert config.bom is not None
    previous = bom_module.load_bom(previous_bom)
    if previous["canonical_candidate_digest"] == config.bom["canonical_candidate_digest"]:
        raise golden.CandidateError("Previous and candidate BOMs must identify different artifacts")
    previous_version = next(
        str(artifact["version"])
        for artifact in golden.bom_artifacts(previous, bom_module.KIND_WHEEL)
        if artifact["name"] == "phlo"
    )
    previous_pins = {
        str(artifact["name"]): str(artifact["version"])
        for artifact in golden.bom_artifacts(previous, bom_module.KIND_WHEEL)
    }
    temporary = Path(tempfile.mkdtemp(prefix="phlo-upgrade-acceptance-"))
    project = temporary / f"{config.project_name}-upgrade"
    links = temporary / "candidate-links"
    staged = candidate_links(config, links)
    target = staged["versions"]["phlo"]
    env = _env(UV_FIND_LINKS=str(links))
    driver = ["uv", "tool", "run", "--from", f"phlo[defaults]=={target}", "phlo", "upgrade"]
    timings: dict[str, float] = {}

    def timed(name, action):
        started = time.monotonic()
        result = action()
        timings[name] = round(time.monotonic() - started, 1)
        return result

    built = {
        str(artifact["name"]): f"{artifact['name']}@{artifact['digest']}"
        for artifact in golden.bom_artifacts(config.bom, bom_module.KIND_FIRST_PARTY_IMAGE)
    }
    succeeded = False
    try:
        timed(
            "previous_start",
            lambda: create_previous_project(project, previous_version, _env(), previous_pins),
        )
        _materialize(project, env, FIRST_PARTITION)
        before = _expect_rows(project, env, ROWS_PER_PARTITION, "before the upgrade")
        previous_images = _built(_containers(project), built)
        if not previous_images:
            raise golden.CandidateError("the previous stack runs no image this release builds")

        plan = timed(
            "plan", lambda: _plan([*driver, "plan", "--to", target, "--json"], project, env)
        )
        token = str(plan["token"])
        # Operator steps the plan named (such as the MinIO image move) may
        # already run candidate images; rollback returns to this state.
        prepared = _built(_containers(project), built)
        applied = timed(
            "apply", lambda: _json([*driver, "apply", token, "--json"], project, env, "applied")
        )
        if _installed(project, env) != target:
            raise golden.CandidateError("the upgraded project does not run the candidate")
        running = _containers(project)
        upgraded_images = _built(running, built)
        # Pulled by digest during apply, so the candidate image is local now.
        expected = {
            service: _image_id(built[name])
            for service, (name, _) in running.items()
            if name in built
        }
        if (
            upgraded_images != expected
            # A release may add services (0.19 split out dagster-code).
            or not prepared.keys() <= upgraded_images.keys()
            or any(upgraded_images[s] == previous_images[s] for s in previous_images)
        ):
            raise golden.CandidateError(
                f"upgraded services do not run the candidate images: {upgraded_images}"
            )
        _expect_rows(project, env, before, "after the upgrade")
        _materialize(project, env, SECOND_PARTITION)
        _expect_rows(project, env, before + ROWS_PER_PARTITION, "after writing on the candidate")

        # The documented way back, started from the upgraded project's own CLI.
        timed(
            "rollback",
            lambda: _json(
                [
                    "uv",
                    "run",
                    "--frozen",
                    "--no-sync",
                    "phlo",
                    "upgrade",
                    "rollback",
                    token,
                    "--confirm",
                    token,
                    "--json",
                ],
                project,
                env,
                "rolled_back",
            ),
        )
        if _installed(project, env) != previous_version:
            raise golden.CandidateError("rollback did not reinstall the previous release")
        if _built(_containers(project), built) != prepared:
            raise golden.CandidateError("rollback did not restore the previous images")
        _expect_rows(project, env, before, "after rollback")
        _materialize(project, env, SECOND_PARTITION)
        _expect_rows(project, env, before + ROWS_PER_PARTITION, "after writing on the rollback")
        succeeded = True
    finally:
        if (project / ".phlo" / "docker-compose.yml").exists():
            subprocess.run(_teardown(config, project), cwd=project, check=False)
        if succeeded:
            golden.remove_tree(temporary)
        else:
            print(f"lakehouse upgrade acceptance state retained at {temporary}", flush=True)
    return {
        "previous_version": previous_version,
        "previous_candidate_digest": previous["canonical_candidate_digest"],
        "candidate_version": target,
        "token": token,
        "backup_id": applied.get("backup_id"),
        "rows_before_upgrade": before,
        "previous_images": previous_images,
        "upgraded_images": upgraded_images,
        "pinned_image_references": staged["pinned_image_references"],
        "seconds": timings,
    }, []


def _teardown(config: golden.RunConfig, project: Path) -> list[str]:
    """Return the command that removes the project's stack.

    This part never builds the operator environment, so a candidate Compose
    file that needs ``phlo secrets exec`` gets the project's own phlo.
    """
    down = golden.compose_command(
        replace(config, project_dir=project, project_name=_compose_project(project)),
        "down",
        "--volumes",
        "--remove-orphans",
    )
    operator = str(config.operator_bin)
    if down[0] == operator:
        return ["uv", "run", "--frozen", "--no-sync", "phlo", *down[1:]]
    return down


def _compose_project(project: Path) -> str:
    working_dir = str(project / ".phlo")
    output = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            f"label=com.docker.compose.project.working_dir={working_dir}",
            "--format",
            '{{.Label "com.docker.compose.project"}}',
        ],
        check=False,
        text=True,
        capture_output=True,
    ).stdout.split()
    return output[0] if output else project.name
