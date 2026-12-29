"""The upgrade acceptance repacks candidate wheels without touching their code."""

from __future__ import annotations

import base64
import hashlib
import importlib
import sys
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

acceptance = importlib.import_module("release_upgrade_acceptance")

DIGEST = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64


def _wheel(directory: Path) -> Path:
    path = directory / "phlo_api-0.19.0-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr("phlo_api/__init__.py", "VERSION = '0.19.0'\n")
        wheel.writestr(
            "phlo_api/service.yaml",
            "image: ghcr.io/phlohouse/phlo-api:0.19.0\n"
            f"other: ghcr.io/phlohouse/phlo-observer:0.2.3@{OTHER}\n"
            "third: postgres:18\n",
        )
        wheel.writestr(
            "phlo_api-0.19.0.dist-info/METADATA",
            "Metadata-Version: 2.4\nName: phlo-api\nVersion: 0.19.0\n\nVersion: 0.19.0 in text\n",
        )
        wheel.writestr("phlo_api-0.19.0.dist-info/RECORD", "stale\n")
    return path


def test_repack_sets_a_local_version_and_pins_first_party_images(tmp_path) -> None:
    source = _wheel(tmp_path)
    output = tmp_path / "out"
    output.mkdir()

    name, version, pinned = acceptance.repack_wheel(
        source, output, {"ghcr.io/phlohouse/phlo-api": DIGEST}
    )

    assert (name, version, pinned) == ("phlo-api", "0.19.0+candidate", 1)
    repacked = output / "phlo_api-0.19.0+candidate-py3-none-any.whl"
    with zipfile.ZipFile(repacked) as wheel:
        files = {name: wheel.read(name) for name in wheel.namelist()}
    assert files["phlo_api/__init__.py"] == b"VERSION = '0.19.0'\n"
    service = files["phlo_api/service.yaml"].decode()
    assert f"ghcr.io/phlohouse/phlo-api:0.19.0@{DIGEST}" in service
    assert f"phlo-observer:0.2.3@{OTHER}" in service
    assert "postgres:18" in service
    metadata = files["phlo_api-0.19.0+candidate.dist-info/METADATA"].decode()
    assert "\nVersion: 0.19.0+candidate\n" in metadata
    assert "Version: 0.19.0 in text" in metadata
    record = files["phlo_api-0.19.0+candidate.dist-info/RECORD"].decode().splitlines()
    for line in record:
        path, digest, size = line.split(",")
        if path.endswith("RECORD"):
            continue
        data = files[path]
        expected = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        assert digest == f"sha256={expected}" and int(size) == len(data)
    assert not any(name.startswith("phlo_api-0.19.0.dist-info/") for name in files)


@pytest.mark.parametrize(
    ("version", "options"),
    [("0.20.1", []), ("0.21.0", ["--stack", "lake"]), ("1.0.0", ["--stack", "lake"])],
)
def test_the_previous_project_is_a_lake_in_every_release(version: str, options: list[str]) -> None:
    assert acceptance._lake_options(version) == options


def test_an_unpinned_older_scaffold_stays_on_its_own_release() -> None:
    """Verify bare phlo packages are constrained to the release being upgraded from."""
    text = (
        "dependencies = [\n"
        '    "phlo",\n'
        '    "phlo-dlt",\n'
        '    "phlo-pandera>=0.1",\n'
        '    "requests",\n'
        "]\n"
    )
    scaffold, constraints = acceptance.release_constraints(
        text, {"phlo": "0.18.0", "phlo-dlt": "0.17.0", "phlo-pandera": "0.16.1"}
    )
    assert scaffold == text.replace('"phlo",', '"phlo[defaults]",')
    assert constraints == ["phlo==0.18.0", "phlo-dlt==0.17.0"]


def test_constraints_join_an_existing_uv_table() -> None:
    """Verify a scaffold with its own [tool.uv] table still gets the release constraints."""
    text = '[project]\nname = "x"\n\n[tool.uv]\npackage = false\n'
    merged = acceptance.with_constraints(text, ["phlo==0.18.0"])
    assert merged == (
        '[project]\nname = "x"\n\n[tool.uv]\n'
        'constraint-dependencies = ["phlo==0.18.0"]\npackage = false\n'
    )
    assert acceptance.with_constraints('[project]\nname = "x"\n', ["phlo==0.18.0"]).endswith(
        '\n\n[tool.uv]\nconstraint-dependencies = ["phlo==0.18.0"]\n'
    )


def test_constraints_merge_into_a_scaffold_that_already_sets_some() -> None:
    """Verify a previous scaffold's own constraints stay, with the release pins appended."""
    text = '[project]\nname = "x"\n\n[tool.uv]\n# hold\nconstraint-dependencies = ["orjson<3.12"]\n'
    merged = acceptance.with_constraints(text, ["phlo==0.18.0", "orjson<3.12"])
    assert merged == (
        '[project]\nname = "x"\n\n[tool.uv]\n# hold\n'
        'constraint-dependencies = ["orjson<3.12", "phlo==0.18.0"]\n'
    )
    spread = '[tool.uv]\nconstraint-dependencies = [\n  "a<1",\n]\npackage = false\n'
    assert acceptance.with_constraints(spread, ["phlo==0.18.0"]) == (
        '[tool.uv]\nconstraint-dependencies = ["a<1", "phlo==0.18.0"]\npackage = false\n'
    )


def test_a_blocked_plan_takes_the_operator_steps_it_names(monkeypatch) -> None:
    """Verify the harness runs what the plan tells the operator, then plans again."""
    blocked = {
        "status": "blocked",
        "data": {"blockers": ["phlo minio migrate-image (preview), then --apply after backup"]},
    }
    envelopes = [blocked, {"status": "planned", "data": {"token": "t"}}]
    ran: list[list[str]] = []
    monkeypatch.setattr(acceptance, "_envelope", lambda args, cwd, env: envelopes.pop(0))
    monkeypatch.setattr(acceptance, "_run", lambda args, cwd, env: ran.append(args) or "")
    driver = ["uv", "tool", "run", "--from", "phlo[defaults]==1.0", "phlo", "upgrade"]
    assert acceptance._plan([*driver, "plan"], Path(), {}) == {"token": "t"}
    assert ran == [[*driver[:-1], "minio", "migrate-image", "--apply"]]


def test_a_plan_blocked_by_anything_else_fails(monkeypatch) -> None:
    blocked = {"status": "blocked", "data": {"blockers": ["docker-compose.yml: edited"]}}
    monkeypatch.setattr(acceptance, "_envelope", lambda args, cwd, env: blocked)
    monkeypatch.setattr(acceptance, "_run", lambda args, cwd, env: pytest.fail("ran a step"))
    with pytest.raises(acceptance.golden.CandidateError, match="blocked"):
        acceptance._plan(["plan"], Path(), {})


def test_teardown_runs_secrets_exec_with_the_projects_own_phlo(monkeypatch) -> None:
    """Verify teardown never needs the operator environment this part does not build."""

    class Config:
        operator_bin = Path("/missing/operator-env/bin/phlo")

    monkeypatch.setattr(acceptance, "replace", lambda config, **changes: config)
    monkeypatch.setattr(acceptance, "_compose_project", lambda project: "demo")
    monkeypatch.setattr(
        acceptance.golden,
        "compose_command",
        lambda config, *parts: [
            str(config.operator_bin),
            "secrets",
            "exec",
            "--",
            "docker",
            *parts,
        ],
    )
    assert acceptance._teardown(Config(), Path()) == [
        *["uv", "run", "--frozen", "--no-sync", "phlo"],
        *["secrets", "exec", "--", "docker", "down", "--volumes", "--remove-orphans"],
    ]
    monkeypatch.setattr(
        acceptance.golden, "compose_command", lambda config, *parts: ["docker", *parts]
    )
    assert acceptance._teardown(Config(), Path()) == [
        "docker",
        "down",
        "--volumes",
        "--remove-orphans",
    ]
