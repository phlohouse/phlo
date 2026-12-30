"""A project in a git repository, with services and an orchestrator that only take notes."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo.deploy.engine import Deployment
from phlo.deploy.hold import current_hold

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

    from phlo.capabilities.interfaces import HeldProject

ASSET = """import pandera.pandas as pa
import phlo


class Orders(pa.DataFrameModel):
    id: int


@phlo.ingest.dlt(table_name="orders", unique_key="id", group="shop", validation_schema=Orders)
def orders(partition_date: str):
    return []
"""


class Repository:
    """The project's folder."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.git("init", "--quiet", "--initial-branch=main")

    def git(self, *arguments: str) -> str:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        command = ["git", *identity, "-c", "commit.gpgsign=false", *arguments]
        done = subprocess.run(command, cwd=self.root, check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def write(self, path: str, content: str) -> None:
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")

    def version(self, tag: str, **files: str) -> str:
        """Commit files (``__`` in a name is a ``/``) as a tagged version."""
        for name, content in files.items():
            self.write(name.replace("__", "/") + ".py", content)
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", tag)
        self.git("tag", tag)
        return self.git("rev-parse", "HEAD")

    @property
    def here(self) -> str:
        return self.git("describe", "--tags", "--always")


class Services:
    """Containers ``web`` and ``worker`` that mount the project, and a ``database``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.up = {"web", "worker", "database"}
        self.versions: dict[str, set[str]] = {}
        self.did: list[str] = []
        self.fail_apply = 0

    def ask(self, module: str, *arguments: str) -> Mapping[str, Any]:
        raise AssertionError("the orchestrator of these tests asks nothing")

    def can_ask(self) -> bool:
        return "web" in self.up

    def running(self) -> set[str]:
        return set(self.up)

    def with_project(self) -> set[str]:
        return {"web", "worker"}

    def stop(self, services: Iterable[str]) -> None:
        names = set(services)
        self.up -= names
        self.did.append(f"stop {' '.join(sorted(names))}")

    def start(self, services: Iterable[str]) -> None:
        names = set(services)
        self.up |= names
        self.did.append(f"start {' '.join(sorted(names))}")

    def apply(self, services: Iterable[str], *, packages: bool) -> None:
        if self.fail_apply:
            self.fail_apply -= 1
            raise RuntimeError("web is not healthy")
        self.start(services)
        if packages:
            self.did.append("build")

    def of_version(self, commit: str) -> set[str]:
        return self.versions.get(commit, set())


class Orchestrator:
    """Runs what ``going`` says, one poll less each time it is asked."""

    def __init__(self, repository: Repository) -> None:
        self.metadata = SimpleNamespace(name="fake")
        self.repository = repository
        self.going: list[list[str]] = []
        self.broken: set[str] = set()
        self.loaded: list[str] = []
        self.released = 0

    def services_starting_runs(self) -> Sequence[str]:
        return ("worker",)

    def hold_runs(self, project: HeldProject) -> Sequence[str]:
        hold = current_hold(project.root)
        assert hold is not None and hold.id == project.hold_id
        return self.going.pop(0) if self.going else []

    def release_runs(self, project: HeldProject) -> None:
        self.released += 1

    def loaded_assets(self, project: HeldProject) -> int:
        assert current_hold(project.root) is not None, "runs could start on unproven code"
        here = self.repository.here
        self.loaded.append(here)
        if here in self.broken:
            raise RuntimeError(f"{here} cannot reach the lakehouse")
        return 1


@pytest.fixture
def repository(tmp_path: Path) -> Repository:
    """A project with versions v1 and v2, and v2 in its folder on the branch main."""
    made = Repository(tmp_path)
    made.write("phlo.yaml", "name: shop\nformat_version: 2\n")
    made.write("pyproject.toml", '[project]\nname = "shop"\nversion = "1"\ndependencies = []\n')
    made.write(".phlo/.gitignore", "*\n!/.gitignore\n!/docker-compose.yml\n")
    made.version("v1", domains__orders=ASSET)
    made.version("v2", domains__orders=ASSET + "# two\n")
    return made


@pytest.fixture
def orchestrator(repository: Repository) -> Orchestrator:
    """What runs the project's jobs."""
    return Orchestrator(repository)


@pytest.fixture
def services(repository: Repository) -> Services:
    """What the project's containers do."""
    return Services(repository.root)


@pytest.fixture
def said() -> list[str]:
    """What the deploys of a test reported."""
    return []


@pytest.fixture
def deployment(
    repository: Repository, services: Services, orchestrator: Orchestrator, said: list[str]
) -> Deployment:
    """The project as a deploy sees it."""
    return Deployment(
        repository.root, services, orchestrator, report=said.append, by="ana", poll_seconds=0.01
    )


@pytest.fixture
def loads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip loading each version in a process of its own, which one test does for real."""
    monkeypatch.setattr("phlo.deploy.engine._check", lambda *_args, **_options: 1)
