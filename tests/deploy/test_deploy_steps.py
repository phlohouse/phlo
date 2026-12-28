"""All that a deploy says and does, in order, and each reason why it refuses."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.deploy import answers, engine, hold, roles
from phlo.deploy.engine import DeployError, Deployment
from phlo.exceptions import PhloConfigError
from phlo.process_lock import hold_lock
from tests.deploy.conftest import Orchestrator, Repository, Services

_LOCK = '[[package]]\nname = "{}"\nversion = "{}"\n'


@pytest.fixture
def notes(
    services: Services,
    orchestrator: Orchestrator,
    said: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> list[str]:
    """What is reported, with what the services, the orchestrator and uv are told between it."""

    def noted(name: str) -> None:
        kept = getattr(orchestrator, name)

        def note(held: Any) -> Any:
            said.append(f"  orchestrator: {name}")
            return kept(held)

        monkeypatch.setattr(orchestrator, name, note)

    services.did = _Indented(said)
    for name in ("hold_runs", "release_runs", "loaded_assets"):
        noted(name)
    monkeypatch.setattr(engine, "_uv", lambda _root: "uv")
    monkeypatch.setattr(
        engine,
        "_run",
        lambda argv, *, cwd, what: said.append(f"  $ {' '.join(argv)} (in {cwd}): {what}"),
    )
    return said


class _Indented(list):
    """Adds what the services did to the messages."""

    def __init__(self, said: list[str]) -> None:
        super().__init__()
        self.said = said

    def append(self, item: str) -> None:
        self.said.append(f"  services: {item}")


def told(notes: Sequence[str], root: Path, *more: str) -> str:
    text = "\n".join([*notes, *more]) + "\n"
    text = text.replace(str(root), "ROOT")
    text = re.sub(r"\b[0-9a-f]{40}\b", "COMMIT", text)
    return re.sub(r"\d{4}-\d\d-\d\dT[0-9:]{8}\+00:00", "NOW", text)


def refused(step: Callable[[], object]) -> str:
    """What the error of a step says, with its hint."""
    with pytest.raises(DeployError) as caught:
        step()
    return f"{caught.value}" + (f"\nhint: {caught.value.hint}" if caught.value.hint else "")


def deploy(deployment: Deployment, version: str) -> None:
    plan = engine.plan_deploy(deployment, version)
    assert plan is not None
    engine.put_live(deployment, plan)


def kept(root: Path) -> str:
    return (root / ".phlo/deploy/versions.json").read_text(encoding="utf-8").rstrip()


@pytest.mark.usefixtures("loads")
def test_a_deploy_of_new_code_and_back(
    repository: Repository, deployment: Deployment, orchestrator: Orchestrator, notes: list[str]
) -> None:
    orchestrator.going = [["orders"], ["orders"], ["orders", "daily"]]
    deploy(deployment, "v1")
    engine.put_live(deployment, engine.plan_back(deployment))
    assert (
        told(notes, repository.root, kept(repository.root))
        == """\
Checking v1 in a separate copy
  services: stop worker
  orchestrator: hold_runs
Waiting for orders
  orchestrator: hold_runs
  orchestrator: hold_runs
Waiting for orders, daily
  orchestrator: hold_runs
Stopping web
  services: stop web
Changing the project's folder to v1
Starting web
  services: start web
Loading the project where it runs
  orchestrator: loaded_assets
Loaded 1 asset
  orchestrator: release_runs
  services: start worker
Checking v2 in a separate copy
  services: stop worker
  orchestrator: hold_runs
Stopping web
  services: stop web
Changing the project's folder to v2
Starting web
  services: start web
Loading the project where it runs
  orchestrator: loaded_assets
Loaded 1 asset
  orchestrator: release_runs
  services: start worker
{
  "live": {
    "commit": "COMMIT",
    "name": "v2",
    "at": "NOW",
    "by": "ana",
    "branch": "main"
  },
  "before": [],
  "log": [
    {
      "version": "v1",
      "commit": "COMMIT",
      "replaced": "COMMIT",
      "at": "NOW",
      "by": "ana",
      "back": false
    },
    {
      "version": "v2",
      "commit": "COMMIT",
      "replaced": "COMMIT",
      "at": "NOW",
      "by": "ana",
      "back": true
    }
  ]
}
"""
    )


@pytest.mark.usefixtures("loads")
def test_a_deploy_of_other_settings_packages_and_services(
    repository: Repository, services: Services, deployment: Deployment, notes: list[str]
) -> None:
    services.up |= {"search"}
    services.versions[repository.git("rev-parse", "v2")] = {"web", "worker", "search"}
    repository.write(".phlo/docker-compose.yml", "services: {}\n")
    project = (repository.root / "pyproject.toml").read_text(encoding="utf-8")
    repository.write("pyproject.toml", project.replace("[]", '["httpx"]'))
    services.versions[repository.version("v3")] = {"web", "worker", "graph"}
    repository.git("checkout", "--quiet", "v2")
    plan = engine.plan_deploy(deployment, "v3")
    assert plan is not None
    engine.put_live(deployment, plan)
    assert (
        told(notes, repository.root, json.dumps(plan.to_dict(), indent=1))
        == """\
Checking v3 in a separate copy
  services: stop worker
  orchestrator: hold_runs
Stopping search, web
  services: stop search web
Changing the project's folder to v3
Installing its Python packages
  $ uv sync --frozen (in ROOT): Installing the packages
Starting the services
  services: start database graph web
  services: build
Loading the project where it runs
  orchestrator: loaded_assets
Loaded 1 asset
  orchestrator: release_runs
  services: start worker
{
 "version": "v3",
 "commit": "COMMIT",
 "replaces": "v2",
 "replaces_commit": "COMMIT",
 "assets": 1,
 "changed_files": [
  {
   "change": "added",
   "path": ".phlo/docker-compose.yml"
  },
  {
   "change": "changed",
   "path": "pyproject.toml"
  }
 ],
 "installs_packages": true,
 "changes_phlo": null,
 "changes_services": true
}
"""
    )


@pytest.mark.usefixtures("loads")
def test_a_deploy_that_does_not_work_and_neither_does_going_back(
    repository: Repository,
    services: Services,
    orchestrator: Orchestrator,
    deployment: Deployment,
    notes: list[str],
) -> None:
    root = repository.root
    orchestrator.broken = {"v1", "v2"}
    problem = refused(lambda: deploy(deployment, "v1"))
    half_way = (root / ".phlo/deploy/under-way.json").read_text(encoding="utf-8").rstrip()
    again = refused(lambda: engine.plan_deploy(deployment, "v1"))
    orchestrator.broken = set()
    assert engine.finish_back(deployment).name == "v2"
    done = refused(lambda: engine.finish_back(deployment))
    assert (
        told(notes, root, problem, half_way, again, done)
        == """\
Checking v1 in a separate copy
  services: stop worker
  orchestrator: hold_runs
Stopping web
  services: stop web
Changing the project's folder to v1
Starting web
  services: start web
Loading the project where it runs
  orchestrator: loaded_assets
v1 did not go live; returning to v2
Stopping web
  services: stop web
Changing the project's folder to v2
Starting web
  services: start web
Loading the project where it runs
  orchestrator: loaded_assets
Stopping web
  services: stop web
Starting web
  services: start web
Loading the project where it runs
  orchestrator: loaded_assets
Loaded 1 asset
  orchestrator: release_runs
  services: start worker
v1 did not go live:
v1 cannot reach the lake
Returning to v2 failed as well, so no run starts now:
v2 cannot reach the lake
hint: fix what it names, then run phlo deploy --back
{
  "target": {
    "commit": "COMMIT",
    "name": "v1",
    "at": "",
    "by": null,
    "branch": null
  },
  "current": {
    "commit": "COMMIT",
    "name": "v2",
    "at": "",
    "by": null,
    "branch": "main"
  },
  "running": [
    "database",
    "web",
    "worker"
  ],
  "packages": false,
  "settings": false
}
The deploy of v1 stopped half-way
hint: return to v2 first: phlo deploy --back
No deploy stopped half-way here
"""
    )


@pytest.mark.usefixtures("loads")
def test_a_deploy_that_fails_and_goes_back(
    repository: Repository, services: Services, deployment: Deployment, notes: list[str]
) -> None:
    services.fail_apply = 1
    problem = refused(lambda: deploy(deployment, "v1"))
    assert (
        told(notes, repository.root, problem)
        == """\
Checking v1 in a separate copy
  services: stop worker
  orchestrator: hold_runs
Stopping web
  services: stop web
Changing the project's folder to v1
Starting web
v1 did not go live; returning to v2
Stopping web
  services: stop web
Changing the project's folder to v2
Starting web
  services: start web
Loading the project where it runs
  orchestrator: loaded_assets
Loaded 1 asset
  orchestrator: release_runs
  services: start worker
v1 did not go live, and v2 is live again:
web is not healthy
"""
    )


@pytest.mark.usefixtures("loads")
def test_a_deploy_that_waits_too_long(
    repository: Repository,
    orchestrator: Orchestrator,
    deployment: Deployment,
    notes: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = iter(range(0, 10_000, 25))
    slept: list[float] = []
    monkeypatch.setattr(
        engine, "time", SimpleNamespace(monotonic=lambda: float(next(clock)), sleep=slept.append)
    )
    orchestrator.going = [[f"run {number}" for number in range(count)] for count in [7] * 9]
    deployment.wait_seconds = 150
    deployment.poll_seconds = 3.0
    problem = refused(lambda: deploy(deployment, "v1"))
    assert slept == [3.0] * 6
    assert (
        told(notes, repository.root, problem)
        == """\
Checking v1 in a separate copy
  services: stop worker
  orchestrator: hold_runs
Waiting for run 0, run 1, run 2, run 3, run 4 and 2 more
  orchestrator: hold_runs
  orchestrator: hold_runs
  orchestrator: hold_runs
Waiting for run 0, run 1, run 2, run 3, run 4 and 2 more
  orchestrator: hold_runs
  orchestrator: hold_runs
  orchestrator: hold_runs
  orchestrator: release_runs
  services: start worker
Still running after 2.5 minutes, so nothing was changed: run 0, run 1, run 2, run 3, run 4 and 2 more
hint: run this again later, or wait longer with --wait-minutes
"""
    )


def test_a_deploy_with_five_or_six_runs_names_up_to_five() -> None:
    names = ["a", "b", "c", "d", "e", "f"]
    assert engine._listed(names[:5]) == "a, b, c, d, e"
    assert engine._listed(names) == "a, b, c, d, e and 1 more"


def test_each_reason_to_refuse_a_version(
    repository: Repository, deployment: Deployment, tmp_path_factory: pytest.TempPathFactory
) -> None:
    root = repository.root
    said = []

    def note(version: str = "v1", *, of: Deployment = deployment) -> None:
        said.append(refused(lambda: engine.plan_deploy(of, version)))

    note("v9")
    note()  # Its jobs run with another orchestrator.
    for number in range(12):
        repository.write(f"workflows/new_{number:02}.py", "")
    note()
    repository.git("add", "--all")
    repository.git("reset", "--quiet", "--hard")
    repository.write("workflows/new.py", "")
    note()
    (root / "workflows/new.py").unlink()
    hold.place_hold(root, "v1")
    with hold_lock(hold.deploy_dir(root) / "pause.lock"):
        note()
    empty = tmp_path_factory.mktemp("empty")
    note(of=Deployment(empty, deployment.services, deployment.orchestrator))
    subprocess.run(["git", "init", "--quiet", str(empty)], check=True)
    note(of=Deployment(empty, deployment.services, deployment.orchestrator))
    note(of=Deployment(root / "workflows", deployment.services, deployment.orchestrator))
    note(of=Deployment(root, deployment.services, SimpleNamespace()))
    said.append(refused(lambda: engine.plan_back(deployment)))
    assert (
        told(said, root)
        == """\
There is no version v9 in this repository
hint: get the newest ones with git fetch --tags, or list them with git tag
v1 runs its jobs with dagster and this project with fake. Each keeps its own runs and schedules, which a deploy does not move
hint: stop the services, check the version out with git, and start them again
The project has uncommitted changes, which a deploy would lose:
  ?? workflows/new_00.py
  ?? workflows/new_01.py
  ?? workflows/new_02.py
  ?? workflows/new_03.py
  ?? workflows/new_04.py
  ?? workflows/new_05.py
  ?? workflows/new_06.py
  ?? workflows/new_07.py
  ?? workflows/new_08.py
  ?? workflows/new_09.py
  and 2 more
hint: commit them or put them away with git stash, then run this again
The project has uncommitted changes, which a deploy would lose:
  ?? workflows/new.py
hint: commit them or put them away with git stash, then run this again
A backup or restore is at work
hint: run this again when it is done
This project has no git commit yet, so there is no version to put live
hint: commit it: git init && git add -A && git commit -m "First version"
This project has no git commit yet, so there is no version to put live
hint: commit it: git init && git add -A && git commit -m "First version"
This project is a folder inside the git repository ROOT, and changing its version would change everything else there
hint: keep the project in a repository of its own
This project's orchestrator cannot hold its runs, so its code cannot be changed safely
There is no version to go back to: phlo deploy has not replaced one here yet
hint: put any version live by its name: phlo deploy VERSION
"""
    )


def test_each_reason_to_refuse_other_packages(
    repository: Repository, deployment: Deployment, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repository.root
    said = []
    for tag, release in (("v3", "1.0"), ("v4", "1.1")):
        repository.write("uv.lock", _LOCK.format("phlo-dlt", release))
        repository.version(tag)
    said.append(refused(lambda: engine.plan_deploy(deployment, "v3")))
    # The project itself, and packages that are not phlo's, are not a release.
    for name in ("pandas", 'phlo-shop"\nsource = { virtual = "." }\nx = "'):
        for tag, release in ((f"{name[:4]}-1", "1.0"), (f"{name[:4]}-2", "1.1")):
            repository.write("uv.lock", _LOCK.format(name, release))
            repository.version(tag)
        target, current = (engine._resolve(root, f"{name[:4]}-{number}") for number in (1, 2))
        assert engine._another_release(root, target, current, back=False) is None
    monkeypatch.setattr("phlo.config.project.runs_without_containers", lambda _root: True)
    target, current = (engine._resolve(root, version) for version in ("v3", "v4"))
    assert engine._another_release(root, target, current, back=False) == ("phlo-dlt", "1.1", "1.0")
    said.append(refused(lambda: engine._another_release(root, target, current, back=True)))
    # Without a lock file, what is installed here counts.
    unlocked = engine._resolve(root, "v2")
    release = engine._another_release(root, target, unlocked, back=False)
    assert release is not None and (release[0], release[2]) == ("phlo-dlt", "1.0")
    assert engine._another_release(root, unlocked, target, back=False) is None

    (root / "uv.lock").unlink()
    monkeypatch.setattr(engine.shutil, "which", lambda _name: "/bin/uv")
    said.append(refused(lambda: engine._uv(root)))
    monkeypatch.setattr(engine.shutil, "which", lambda _name: None)
    said.append(refused(lambda: engine._uv(root)))
    said.append(refused(lambda: engine.plan_deploy(deployment, "v3")))
    assert (
        told(said, root)
        == """\
v3 uses phlo-dlt 1.0 and this project runs 1.1. Changing the phlo release also changes the services and their data, which a deploy does not do
hint: change it with phlo upgrade, commit the result, and deploy that
v3 uses phlo-dlt 1.0 and this project runs 1.1. The older release may not read what the newer one wrote
hint: restore the backup that was made before the change: phlo backup list
This version changes pyproject.toml and has no uv.lock, so what to install is not fixed
hint: run uv lock, commit uv.lock, and deploy that
This version changes the Python packages, and installing them needs uv
hint: install uv: https://docs.astral.sh/uv/
phlo deploy needs git, which is not installed on this machine
"""
    )


@pytest.mark.usefixtures("loads")
def test_a_version_that_left_the_repository_is_not_gone_back_to(
    repository: Repository, deployment: Deployment
) -> None:
    root = repository.root
    gone = engine.LiveVersion("0" * 40, None, "2026-12-23T08:00:00+00:00")
    here = engine._folder_version(root)
    engine._write_versions(root, engine.Versions(live=here, before=[gone]))
    first = refused(lambda: engine.plan_back(deployment))
    engine._write_versions(root, engine.Versions(live=gone, before=[]))
    second = refused(lambda: engine.plan_back(deployment))
    engine._write_versions(root, engine.Versions(live=here, before=[here]))
    third = refused(lambda: engine.plan_back(deployment))
    assert first == second
    assert (
        told([first, third], root)
        == """\
0000000000 is no longer in this repository
hint: get it with git fetch, then run this again
The folder already has v2
hint: put it live: phlo deploy v2
"""
    )


def test_a_version_with_other_packages_is_loaded_with_them(
    repository: Repository, deployment: Deployment, notes: list[str]
) -> None:
    root = repository.root
    repository.write("uv.lock", 'source = { directory = "../shared" }\n')
    repository.write(".phlo/.env.local", "SECRET=x\n")
    repository.version("v3")
    copy = root / ".phlo/deploy/check"
    seen: list[str] = []

    def run(argv: Sequence[str], *, cwd: Path, what: str) -> str:
        notes.append(f"  $ {' '.join(argv)} (in {cwd}): {what}")
        links = [item.name for item in (cwd / ".phlo").iterdir() if item.is_symlink()]
        seen.append(f"{(cwd / 'uv.lock').read_text()}links: {links}")
        return 'a library said this\n{"assets": 4, "orchestrator": "fake"}\n'

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(engine, "_run", run)
        assert engine._check(deployment, engine._resolve(root, "v3"), packages=True) == 4
        assert engine._check(deployment, engine._resolve(root, "v3"), packages=False) == 4
        patch.setattr(engine, "_run", lambda *_args, **_kw: json.dumps({"error": f"{copy}/a.py"}))
        broken = engine._resolve(root, "v3")
        problem = refused(lambda: engine._check(deployment, broken, packages=False))
    assert not copy.exists() and (root / ".phlo/.env.local").exists()
    beside = str(root.parent)
    text = told(notes, root, *seen, problem).replace(beside, "BESIDE")
    assert (
        told([text.rstrip().replace(sys.executable, "PYTHON")], root)
        == """\
Installing the packages of v3 in a separate copy
  $ uv sync --frozen (in ROOT/.phlo/deploy/check): Installing its packages
  $ ROOT/.phlo/deploy/check/.venv/bin/python -m phlo.deploy.check (in ROOT/.phlo/deploy/check): Loading v3
  $ PYTHON -m phlo.deploy.check (in ROOT/.phlo/deploy/check): Loading v3
source = { directory = "BESIDE/shared" }
links: ['.env.local']
source = { directory = "BESIDE/shared" }
links: ['.env.local']
source = { directory = "../shared" }
links: ['.env.local']
v3 does not load, so nothing was changed:
a.py
"""
    )


def test_a_command_of_a_deploy_has_its_own_surroundings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VIRTUAL_ENV", "/elsewhere")
    monkeypatch.setenv("KEPT", "yes")
    ask = (
        "import os; print([os.environ.get(name) for name in "
        "('VIRTUAL_ENV', 'KEPT', 'PHLO_PROJECT_PATH', 'PHLO_RUN_JOURNAL')], os.getcwd())"
    )
    said = engine._run([sys.executable, "-c", ask], cwd=tmp_path, what="Asking")
    assert said == f"[None, 'yes', '{tmp_path}', 'false'] {tmp_path}\n"
    fail = "import sys; print(*range(30), sep='\\n'); sys.exit('broken')"
    problem = refused(
        lambda: engine._run([sys.executable, "-c", fail], cwd=tmp_path, what="Trying")
    )
    # The last 25 lines, of which one is empty and one what went wrong.
    assert problem.splitlines() == ["Trying failed:", *map(str, range(7, 30)), "", "broken"]


def test_the_log_keeps_the_last_two_hundred_changes(tmp_path: Path) -> None:
    log = [{"version": number} for number in range(203)]
    engine._write_versions(tmp_path, engine.Versions(log=log))
    versions = engine.read_versions(tmp_path)
    assert (versions.live, versions.before) == (None, [])
    assert [entry["version"] for entry in versions.log] == list(range(3, 203))


def test_the_first_version_is_kept_with_who_put_it_live(repository: Repository) -> None:
    engine.record_first(repository.root, by="ana")
    assert (
        told([kept(repository.root)], repository.root)
        == """\
{
  "live": {
    "commit": "COMMIT",
    "name": "v2",
    "at": "NOW",
    "by": "ana",
    "branch": "main"
  },
  "before": [],
  "log": [
    {
      "version": "v2",
      "commit": "COMMIT",
      "replaced": null,
      "at": "NOW",
      "by": "ana",
      "back": false
    }
  ]
}
"""
    )


@pytest.mark.parametrize(
    ("path", "settings"),
    [
        ("phlo.yaml", True),
        ("extra/more.yaml", True),
        (".phlo/overrides/compose.yaml", True),
        ("access/roles.yaml", True),
        ("accessories/a.py", False),
        ("workflows/orders.py", False),
    ],
)
def test_a_change_of_settings_is_told_from_one_of_code(path: str, settings: bool) -> None:
    here = engine.LiveVersion("1" * 40, "v1", "")
    files = frozenset({"phlo.yaml", "extra/more.yaml"})
    plan = engine.Plan(here, here, 1, (("changed", path),), settings_files=files)
    assert plan.settings is settings
    if path != "extra/more.yaml":
        assert engine.Plan(here, here, 1, (("changed", path),)).settings is settings


def test_the_files_that_differ_are_named_with_how(repository: Repository) -> None:
    repository.write("workflows/new one.py", "")
    repository.write("workflows/orders.py", "")
    repository.git("rm", "--quiet", "--cached", "pyproject.toml")
    (repository.root / "pyproject.toml").unlink()
    repository.version("v3")
    assert engine._changed_files(repository.root, "v2", "v3") == (
        ("deleted", "pyproject.toml"),
        ("added", "workflows/new one.py"),
        ("changed", "workflows/orders.py"),
    )


@pytest.mark.parametrize("up", [{"web"}, set()])
def test_a_hold_that_was_left_behind_starts_what_it_stopped(
    repository: Repository,
    services: Services,
    deployment: Deployment,
    notes: list[str],
    up: set[str],
) -> None:
    root = repository.root
    services.up = set(up)
    hold.place_hold(root, "v1")
    with hold.only_deploy(root):
        assert not engine.drop_stale_hold(deployment)
    assert hold.current_hold(root) is not None
    assert engine.drop_stale_hold(deployment)
    assert notes == (["  orchestrator: release_runs", "  services: start worker"] if up else [])
    assert services.up == ({"web", "worker"} if up else set())


# --------------------------------------------------------------------------- the hold


def refusal(root: Path) -> str:
    with (
        pytest.raises(hold.DeployUnderWay) as caught,
        hold.starting_runs(root, "phlo materialize orders"),
    ):
        pass
    assert isinstance(caught.value, PhloConfigError)
    assert not list((root / ".phlo/deploy/launches").iterdir())
    return "\n".join([caught.value.message, *caught.value.suggestions])


def test_each_reason_why_nothing_starts(tmp_path: Path) -> None:
    (tmp_path / ".phlo").mkdir()
    said = []
    with hold_lock(hold.deploy_dir(tmp_path) / "pause.lock"):
        said.append(refusal(tmp_path))
    placed = hold.place_hold(tmp_path, "v1")
    assert hold.current_hold(tmp_path) == placed
    said.append(refusal(tmp_path))
    with hold.only_deploy(tmp_path) as mine, hold.only_deploy(tmp_path) as other:
        assert (mine, other) == (True, False)
        said.append(refusal(tmp_path))
    hold.place_hold(tmp_path, "")
    said.append(refusal(tmp_path))
    hold.lift_hold(tmp_path)
    hold.lift_hold(tmp_path)
    assert hold.current_hold(tmp_path) is None
    assert (
        told(said, tmp_path)
        == """\
A backup or restore is at work, so nothing new starts until it is done
Try again in a moment
The deploy of v1 stopped half-way, so nothing starts on this code
Undo it, so that jobs start again: phlo deploy --back
v1 is being put live, so nothing new starts until that is done
Try again in a moment
See how it stands: phlo deploy --status
This machine is going to sleep, so nothing new starts
Try again in a minute
"""
    )


def test_a_command_that_begins_runs_is_seen_until_it_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("UNDER_PHLO_COMMAND", raising=False)
    with hold.starting_runs(tmp_path, "phlo materialize"):
        assert not (tmp_path / ".phlo").exists()  # Not a project, so nothing is kept.
    (tmp_path / ".phlo").mkdir()
    with hold.starting_runs(tmp_path, ""):
        assert hold.running_commands(tmp_path) == ["a phlo command"]
        assert hold.os.environ["UNDER_PHLO_COMMAND"] == "1"
        # What it starts goes on under it, also while another holds everything off.
        hold.place_hold(tmp_path, "v1")
        with hold.starting_runs(tmp_path, "phlo dbt build"):
            assert hold.running_commands(tmp_path) == ["a phlo command"]
    assert "UNDER_PHLO_COMMAND" not in hold.os.environ
    # One that was killed left its file, and its lock went with it.
    launches = tmp_path / ".phlo/deploy/launches"
    (launches / "old.txt").write_text("phlo watch")
    assert hold.running_commands(tmp_path) == []
    assert list(launches.iterdir()) == []
    assert (tmp_path / ".phlo/deploy/.gitignore").read_text() == "*\n"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[float]]:
    """A clock that moves only when somebody sleeps, with how long they did."""
    slept: list[float] = []
    monkeypatch.setattr(
        hold, "time", SimpleNamespace(monotonic=lambda: sum(slept), sleep=slept.append)
    )
    yield slept


def test_a_backup_waits_for_what_runs_and_then_holds_all_off(
    tmp_path: Path, clock: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    busy = iter([["phlo watch"], ["phlo watch"], [], []])
    deploys = iter([False, True, True, False])
    monkeypatch.setattr(hold, "running_commands", lambda _root: next(busy))
    monkeypatch.setattr(hold, "deploy_at_work", lambda _root: next(deploys))
    said: list[str] = []
    with hold.no_new_runs(tmp_path, wait_seconds=60, progress=said.append):
        assert hold.paused(tmp_path)
    assert not hold.paused(tmp_path)
    assert said == [
        "Waiting for phlo watch",
        "Waiting for phlo watch, a deploy",
        "Waiting for a deploy",
    ]
    assert clock == [0.5, 0.5, 0.5]


def test_a_backup_gives_up_when_another_is_at_work(tmp_path: Path, clock: list[float]) -> None:
    said: list[str] = []
    with (
        hold_lock(hold.deploy_dir(tmp_path) / "pause.lock"),
        pytest.raises(TimeoutError) as caught,
        hold.no_new_runs(tmp_path, wait_seconds=90, progress=said.append),
    ):
        pass
    assert str(caught.value) == "still running after 1.5 minutes: another backup or restore"
    assert said == ["Waiting for another backup or restore"]
    assert sum(clock) == 90.5


# --------------------------------------------------------------------------- roles


def test_roles_go_aside_and_come_back(repository: Repository) -> None:
    root = repository.root
    ours, theirs = roles.FILES
    repository.write(ours, "ana: admin\n")
    repository.write(theirs, "p: 1\n")
    repository.version("v3")
    repository.write(ours, "ana: admin\nbob: viewer\n")
    (root / theirs).unlink()
    assert roles.changed(root) == {
        ours: roles.ChangedFile("ana: admin\n", "ana: admin\nbob: viewer\n"),
        theirs: roles.ChangedFile("p: 1\n", None),
    }
    # The version before them has neither file: one is as here, the other is not.
    assert list(roles.in_the_way(root, "v2")) == [ours]
    assert roles.in_the_way(root, "v3") == {}
    roles.set_aside(root)
    roles.clear(root)
    assert roles.changed(root) == {}
    roles.set_aside(root)  # The first time counts.
    roles.put_back(root, "v3", "v3")
    assert (root / ours).read_text() == "ana: admin\nbob: viewer\n"
    assert not (root / theirs).exists()
    roles.clear(root)
    roles.put_back(root, "v2", "v3")
    assert roles.changed(root) == {}
    roles.forget(root)
    roles.forget(root)
    assert not (root / ".phlo/deploy/roles-kept.json").exists()


def test_going_back_waits_for_a_deploy_that_is_at_work(
    repository: Repository, deployment: Deployment
) -> None:
    with hold.only_deploy(repository.root):
        assert refused(lambda: engine.finish_back(deployment)) == (
            "Another deploy is under way\nhint: see it: phlo deploy --status"
        )


@pytest.mark.parametrize(("files", "more"), [(10, False), (11, True)])
def test_ten_changed_files_are_named(
    repository: Repository, deployment: Deployment, files: int, more: bool
) -> None:
    for number in range(files):
        repository.write(f"workflows/new_{number:02}.py", "")
    said = refused(lambda: engine.plan_deploy(deployment, "v1"))
    assert "new_09.py" in said and ("\n  and 1 more\n" in said) is more


def test_a_copy_loses_its_links_and_not_what_they_lead_to(tmp_path: Path) -> None:
    copy = tmp_path / "copy"
    (copy / ".phlo").mkdir(parents=True)
    kept = tmp_path / "secrets"
    kept.mkdir()
    (kept / ".env").write_text("KEY=x\n")
    (copy / ".phlo" / "own").write_text("")
    (copy / ".phlo" / "secrets").symlink_to(kept)
    links = engine._leftover_links(copy)
    assert links == [copy / ".phlo" / "secrets"]
    engine._remove_copy(tmp_path, copy, links)
    assert not copy.exists() and (kept / ".env").read_text() == "KEY=x\n"
    assert engine._leftover_links(copy) == []


def test_an_answer_is_read_from_the_last_line(capsys: pytest.CaptureFixture[str]) -> None:
    assert answers.answer(lambda: {"assets": 2}) == 0
    assert answers.last_json(f"noise\n{capsys.readouterr().out}") == {"assets": 2}
    assert answers.answer(lambda: {}[()]) == 0
    assert answers.last_json(capsys.readouterr().out) == {"error": "()"}
    for nothing in ("", "\n", "[1]"):
        with pytest.raises(ValueError, match="gave no answer"):
            answers.last_json(nothing)
