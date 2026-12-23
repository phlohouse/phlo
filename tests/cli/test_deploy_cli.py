"""CLI tests for ``phlo deploy`` on the repository, services and orchestrator of tests/deploy."""

from __future__ import annotations

import json
from pathlib import Path

import click
import pytest
from click.testing import CliRunner, Result

from phlo.cli.commands import deploy
from phlo.cli.starts_runs import starts_runs
from phlo.deploy.engine import Deployment, WrittenTable
from phlo.deploy.hold import current_hold, lift_hold, place_hold, running_commands
from tests.deploy.conftest import (  # noqa: F401  # reason: fixtures
    Repository,
    deployment,
    loads,
    orchestrator,
    repository,
    said,
    services,
)

pytestmark = pytest.mark.usefixtures("loads")


@pytest.fixture(autouse=True)
def _project(
    repository: Repository,  # noqa: F811  # reason: fixture
    deployment: Deployment,  # noqa: F811  # reason: fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(repository.root)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(repository.root))
    monkeypatch.setattr(deploy, "_deployment", lambda _root, *, wait_minutes: deployment)
    monkeypatch.setattr(
        "phlo.deploy.engine.written_since",
        lambda _root, _moment: [WrittenTable("orders", 2, "2026-12-23T10:00:00Z")],
    )


def _phlo(*arguments: str) -> Result:
    return CliRunner().invoke(deploy.deploy_cmd, [*arguments])


def test_deploy_status_and_back(repository: Repository) -> None:  # noqa: F811  # reason: fixture
    assert (
        "No version was put live with phlo deploy yet. The folder has v2."
        in _phlo("--status").output
    )

    refused = _phlo("v1")  # Nobody is there to say yes.
    assert refused.exit_code == 2 and repository.here == "v2"
    assert "v1 loads, with 1 asset. It replaces v2 and changes 1 file:" in refused.output
    assert "changed  workflows/orders.py" in refused.output

    result = _phlo("v1", "--yes")
    assert result.exit_code == 0, result.output
    assert "v1 is live. Every run from now on is marked with it." in result.output
    assert "v1 is live already" in _phlo("v1").output

    status = _phlo("--status").output
    assert "v1 is live since" in status and "put live by ana" in status
    assert "Written since: orders" in status and "Return to v2 with: phlo deploy --back" in status

    back = _phlo("--back", "--yes")
    assert back.exit_code == 0, back.output
    assert "Written since v1 went live. Going back changes no data:" in back.output
    assert "orders  2 runs" in back.output and repository.here == "v2"


def test_json_and_dry_run(repository: Repository) -> None:  # noqa: F811  # reason: fixture
    planned = json.loads(_phlo("v1", "--dry-run", "--json").stdout)
    assert planned["status"] == "planned" and repository.here == "v2"
    done = json.loads(_phlo("v1", "--yes", "--json").stdout)
    assert (done["status"], done["data"]["version"], done["data"]["replaces"]) == (
        "deployed",
        "v1",
        "v2",
    )
    status = json.loads(_phlo("--status", "--json").stdout)["data"]
    assert status["live"]["name"] == "v1" and status["before"][0]["name"] == "v2"
    assert status["deploying"] is None and status["stopped_half_way"] is None


@pytest.mark.parametrize("as_json", [False, True])
def test_back_after_a_deploy_that_changed_nothing_keeps_the_live_version(
    repository: Repository,  # noqa: F811  # reason: fixture
    as_json: bool,
) -> None:
    assert _phlo("v1", "--yes").exit_code == 0  # So there is a version before the live one.
    place_hold(repository.root, "v2")
    assert "The deploy of v2 stopped before it changed anything" in _phlo("--status").output
    assert json.loads(_phlo("--status", "--json").stdout)["data"]["stopped_half_way"] == "v2"

    result = _phlo("--back", "--yes", *(["--json"] if as_json else []))
    assert result.exit_code == 0, result.output
    if as_json:
        assert json.loads(result.stdout)["status"] == "restored"
    else:
        assert "v1 is still live, and jobs start again" in result.output
    assert repository.here == "v1" and current_hold(repository.root) is None


def test_what_cannot_be_done_says_what_to_do() -> None:
    unknown = _phlo("v9", "--yes")
    assert (
        unknown.exit_code == 1
        and "Next: get the newest ones with git fetch --tags" in unknown.output
    )
    assert _phlo().exit_code == 2 and _phlo("v1", "--back").exit_code == 2


def test_commands_that_start_runs_are_refused_during_a_deploy(
    repository: Repository,  # noqa: F811  # reason: fixture
) -> None:
    seen: list[list[str]] = []

    @click.command()
    @click.option("--dry-run", is_flag=True)
    @starts_runs
    def materialize(dry_run: bool) -> None:
        seen.append(running_commands(repository.root))

    def run(*arguments: str) -> Result:
        return CliRunner().invoke(materialize, [*arguments])

    assert run().exit_code == 0 and len(seen[0]) == 1
    place_hold(repository.root, "v1")
    refused = run()
    assert refused.exit_code == 1 and "v1" in str(refused.exception)
    assert run("--dry-run").exit_code == 0 and seen[1:] == [[]]
    lift_hold(repository.root)
    assert run().exit_code == 0


def test_containers_with_the_project_are_found_in_its_compose_file(tmp_path: Path) -> None:
    (tmp_path / ".phlo").mkdir(exist_ok=True)
    (tmp_path / ".phlo/docker-compose.yml").write_text(
        """services:
  web: {volumes: ["../:/app:ro", "data:/data"]}
  worker: {volumes: [{type: bind, source: .., target: /app}]}
  database: {volumes: ["../data:/data"]}
  tool: {profiles: [extra]}
""",
        encoding="utf-8",
    )
    assert deploy._Containers(tmp_path, "web").with_project() == {"web", "worker"}


def test_a_versions_services_are_its_default_ones_and_those_it_enables(
    repository: Repository,  # noqa: F811  # reason: fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository.write(
        ".phlo/docker-compose.yml",
        "services:\n  web: {}\n  search: {}\n  api: {profiles: [api]}\n  bi: {profiles: [bi]}\n",
    )
    repository.write("phlo.yaml", "services:\n  enabled: [api]\n  search: {enabled: false}\n")
    containers = deploy._Containers(repository.root, "web")
    assert containers.of_version(repository.version("v3")) == {"web", "api"}

    def ran(*_arguments: object) -> None:
        raise AssertionError("without a service, this would start the whole stack")

    monkeypatch.setattr(deploy, "_quiet", ran)
    containers.apply({"gone"}, packages=False)
