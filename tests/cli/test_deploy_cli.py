"""CLI tests for ``phlo deploy`` on the repository, services and orchestrator of tests/deploy."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import click
import pytest
from click.testing import CliRunner, Result

from phlo.cli.authorization import person_here
from phlo.cli.commands import deploy
from phlo.cli.starts_runs import starts_runs
from phlo.deploy.engine import DeployError, Deployment, WrittenTable
from phlo.deploy.hold import current_hold, lift_hold, place_hold, running_commands
from phlo.upgrade.engine import CommandResult
from tests.deploy.conftest import (  # noqa: F401  # reason: fixtures
    deployment,
    loads,
    orchestrator,
    repository,
    said,
    services,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tests.deploy.conftest import (  # noqa: F401  # reason: fixtures
        Repository,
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
    assert "changed  domains/orders.py" in refused.output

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


def test_a_project_without_a_phlo_yaml_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)
    refused = _phlo("--status")
    assert refused.exit_code == 1 and "no phlo.yaml" in str(refused.exception) + refused.output


def test_the_same_version_again_changes_nothing(
    repository: Repository,  # noqa: F811  # reason: fixture
) -> None:
    assert _phlo("v1", "--yes").exit_code == 0
    again = json.loads(_phlo("v1", "--yes", "--json").stdout)
    assert (again["status"], again["data"]) == ("unchanged", {"version": "v1"})


def test_a_long_plan_is_cut(repository: Repository) -> None:  # noqa: F811  # reason: fixture
    many = {f"notes__n{number:03}": "x = 1\n" for number in range(60)}
    repository.version("v3", **many)
    planned = _phlo("v1", "--dry-run").output
    shown = planned.count("notes/n")
    assert 0 < shown < 60
    # The changed pipeline comes before the notes.
    assert f"and {60 - shown} more: git diff --stat" in planned


def test_the_status_says_what_happened_since(
    repository: Repository,  # noqa: F811  # reason: fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _phlo("v1", "--yes").exit_code == 0
    assert "The folder was changed since" not in _phlo("--status").output
    repository.write("domains/orders.py", "# another\n")
    assert "The folder was changed since: it has v1" in _phlo("--status").output
    repository.git("checkout", "--quiet", "--", ".")

    tables = [WrittenTable(f"t{number}", 1, "2026-12-23T10:00:00Z") for number in range(7)]
    monkeypatch.setattr("phlo.deploy.engine.written_since", lambda _root, _moment: tables)
    assert "Written since: t0, t1, t2, t3, t4 and 2 more" in _phlo("--status").output
    monkeypatch.setattr("phlo.deploy.engine.written_since", lambda _root, _moment: [])
    assert "Written since" not in _phlo("--status").output
    assert "No table was written since v1 went live." in _phlo("--back", "--yes").output


@pytest.mark.parametrize("as_json", [False, True])
def test_a_deploy_that_stopped_half_way_is_taken_back(
    repository: Repository,  # noqa: F811  # reason: fixture
    services: Any,  # noqa: F811  # reason: fixture
    as_json: bool,
) -> None:
    def killed(_names: Any, *, packages: bool) -> None:
        raise KeyboardInterrupt

    here = repository.git("rev-parse", "HEAD")
    services.apply, works = killed, services.apply
    _phlo("v1", "--yes")
    services.apply = works
    status = _phlo("--status").output
    assert "The deploy of v1 stopped half-way, and no run starts." in status
    assert "Return to v2 with: phlo deploy --back" in status

    back = _phlo("--back", "--yes", *(["--json"] if as_json else []))
    assert back.exit_code == 0, back.output
    if as_json:
        answer = json.loads(back.stdout)
        assert (answer["status"], answer["data"]) == ("restored", {"live": here})
    else:
        assert "v2 is live again." in back.output
    assert repository.here == "v2" and current_hold(repository.root) is None


def test_the_status_during_a_deploy(
    repository: Repository,  # noqa: F811  # reason: fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    place_hold(repository.root, "v1")
    monkeypatch.setattr("phlo.deploy.hold.deploy_at_work", lambda _root: True)
    status = _phlo("--status").output
    assert "v1 is being put live, since 2" in status and "stopped" not in status


# --- the real services -------------------------------------------------------------------------


def _module(folder: Path, name: str, code: str) -> None:
    (folder / f"{name}.py").write_text(code)


def test_a_project_of_processes_answers_from_this_environment(tmp_path: Path) -> None:
    here = deploy._Processes(tmp_path)
    _module(tmp_path, "good", "import sys\nprint('noise')\nprint('{\"n\": \"%s\"}' % sys.argv[1])")
    _module(tmp_path, "refuses", 'print(\'{"error": "No assets."}\')')
    _module(tmp_path, "breaks", "import sys\nprint('it is broken', file=sys.stderr)\nsys.exit(3)")
    _module(tmp_path, "chats", "print('hello')")
    assert here.can_ask()
    assert here.ask("good", "7") == {"n": "7"}
    for module, says in (
        ("refuses", "No assets."),
        ("breaks", "it is broken"),
        ("chats", "hello"),
    ):
        with pytest.raises(DeployError, match=says):
            here.ask(module)


def test_the_processes_of_a_project_are_stopped_and_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    did: list[Any] = []

    def stop(names: list[str]) -> None:
        print("Stopping")
        did.append(("stop", names))

    monkeypatch.setattr("phlo.cli.commands.services.processes.stop", stop)
    monkeypatch.setattr(
        "phlo.cli.commands.services.processes.running", lambda _root: {"api": 1, "dbos": 2}
    )
    monkeypatch.setattr("phlo.cli.commands.services.processes._enabled", lambda _root: ["api"])
    monkeypatch.setattr(deploy, "_quiet", lambda command, _root, _what: did.append(command))
    here = deploy._Processes(tmp_path)
    assert here.with_project() == {"api", "dbos"}
    here.stop(["dbos", "api"])
    here.stop([])
    here.start([])
    here.apply(["dbos", "api"], packages=True)
    here.start(["dbos", "api"])
    start = ["services", "start", "--service"]
    assert did == [("stop", ["api", "dbos"]), [*start, "api"], [*start, "api,dbos"]]
    # A --json answer has standard output to itself.
    heard = capsys.readouterr()
    assert (heard.out, heard.err) == ("", "Stopping\n")


def test_the_services_of_a_version_are_in_its_settings(
    repository: Repository,  # noqa: F811  # reason: fixture
) -> None:
    repository.write("phlo.yaml", "name: shop\nservices: {api: {enabled: true}}\n")
    commit = repository.version("v3")
    repository.write("phlo.yaml", "name: shop\n")
    assert deploy._Processes(repository.root).of_version(commit) == {"api"}


def test_a_command_of_phlo_is_quiet_unless_it_fails(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    deploy._quiet(["--version"], tmp_path, "Asking")
    assert capfd.readouterr() == ("", "")
    with pytest.raises(DeployError, match=r"Asking failed:\n[\s\S]*no-such-command"):
        deploy._quiet(["no-such-command"], tmp_path, "Asking")


class _Compose:
    """Containers that only take notes."""

    def __init__(self, *_arguments: Any) -> None:
        self.did: list[Any] = []
        self.sick: list[str] = []

    def running_services(self) -> tuple[str, ...]:
        return ("worker", "db")

    def profiles_for(self, names: list[str]) -> list[str]:
        return [f"of-{name}" for name in names]

    def stop_services(self, names: list[str], profiles: list[str]) -> None:
        self.did.append(("stop", names, profiles))

    def start_services(self, names: list[str], profiles: list[str]) -> None:
        self.did.append(("start", names, profiles))

    def wait_healthy(self, _names: list[str], _seconds: float) -> list[str]:
        return self.sick

    def exec_input(self, service: str, command: list[str], *, input: Any, user: Any) -> Any:
        self.did.append((service, command[0], command[-2:], user))
        return CommandResult(0, 'started\n{"assets": 3}\n', "")


@pytest.fixture
def containers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr("phlo.secret_rotation.RotationStack", _Compose)
    made = deploy._Containers(tmp_path, "worker")
    return made, made._stack


def test_containers_are_stopped_started_and_waited_for(containers: Any) -> None:
    here, stack = containers
    assert here.running() == {"db", "worker"} and here.can_ask()
    here.stop(["worker", "db"])
    here.start(["worker", "db"])
    names = (["db", "worker"], ["of-db", "of-worker"])
    assert stack.did == [("stop", *names), ("start", *names)]
    stack.sick = ["db"]
    with pytest.raises(DeployError, match="Not healthy after .* seconds: db"):
        here.start(["db"])


@pytest.mark.parametrize("identity", [[], ["--user", "7:7", "-e", "HOME=/tmp"]])
def test_containers_answer_as_the_person_who_asks(
    containers: Any, monkeypatch: pytest.MonkeyPatch, identity: list[str]
) -> None:
    here, stack = containers
    monkeypatch.setattr(
        "phlo.cli.infrastructure.compose.host_identity_exec_args", lambda _service: identity
    )
    assert here.ask("phlo.some", "x") == {"assets": 3}
    ((service, first, last, user),) = stack.did
    assert service == "worker" and "phlo.some" in str(last) and "x" in str(last[-1])
    assert (first == "env", user) == (bool(identity), "7:7" if identity else None)


def test_only_the_services_of_the_compose_file_are_started(
    containers: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    here, _ = containers
    commands: list[list[str]] = []
    monkeypatch.setattr(deploy, "_quiet", lambda command, _root, _what: commands.append(command))
    (tmp_path / ".phlo").mkdir(exist_ok=True)
    (tmp_path / ".phlo/docker-compose.yml").write_text("services: {web: {}, db: {}}\n")
    here.apply(["gone"], packages=True)
    here.apply(["web", "gone", "db"], packages=False)
    here.apply(["web"], packages=True)
    start = ["services", "start", "--service"]
    assert commands == [[*start, "db,web"], [*start, "web", "--build"]]


def test_without_a_service_for_the_code_this_environment_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo.secret_rotation.RotationStack", _Compose)
    _module(tmp_path, "good", "print('{}')")
    here = deploy._Containers(tmp_path, None)
    assert here.can_ask() and here.ask("good") == {}


def test_who_deploys(monkeypatch: pytest.MonkeyPatch) -> None:
    subject = SimpleNamespace(subject="ana")
    monkeypatch.setattr(
        "phlo.cli.authorization.CliPrincipalResolver.resolve", staticmethod(lambda: subject)
    )
    assert person_here() == "ana"
    subject.subject = "anonymous"
    monkeypatch.setattr("getpass.getuser", lambda: "bo")
    assert person_here() == "bo"

    def nobody() -> str:
        raise KeyError("uid")

    monkeypatch.setattr("getpass.getuser", nobody)
    assert person_here() is None


@pytest.mark.parametrize("plain", [True, False])
def test_a_deployment_uses_what_the_project_has(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    plain: bool,
) -> None:
    monkeypatch.undo()
    monkeypatch.setattr("phlo.secret_rotation.RotationStack", _Compose)
    monkeypatch.setattr("phlo.config.project.runs_without_containers", lambda _root: plain)
    active = SimpleNamespace(exec_service_name=lambda: "worker")
    monkeypatch.setattr("phlo.orchestrators.selection.get_active_orchestrator", lambda: active)
    made = deploy._deployment(tmp_path, wait_minutes=2)
    assert isinstance(made.services, deploy._Processes if plain else deploy._Containers)
    assert made.wait_seconds == 120 and made.orchestrator is active
    made.report("Waiting")
    assert capsys.readouterr() == ("", "Waiting\n")
