"""``phlo secrets list --details`` and ``phlo secrets set --apply``, as Observatory uses them."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from click.testing import CliRunner

from phlo import secret_rotation as rotation
from phlo.cli.commands import secret_change, secret_overview
from phlo.cli.main import cli
from phlo.config import project_secrets as store
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.config.secret_ages import secret_ages, set_secret_ages
from phlo.plugins.discovery._service_definition import ServiceDefinition
from phlo.secret_readers import readers_of_containers

LONG_AGO = "2026-01-01T00:00:00+00:00"
CODE = [{"source": "phlo-project-secrets", "target": "/run/secrets/x"}]
COMPOSE = {
    "services": {
        "db": {"secrets": [{"source": "pw"}]},
        "charts": {"configs": [{"source": "charts-env"}]},
        "worker": {"secrets": CODE},
        "setup": {"restart": "no", "environment": {"PW": "${DB_PASSWORD}"}},
        "proxy": {"environment": {"USER": "x"}},
    },
    "secrets": {"pw": {"environment": "DB_PASSWORD"}},
    "configs": {"charts-env": {"content": "ADMIN=${CHARTS_PASSWORD}\nDB=${DB_PASSWORD}\n"}},
}


def _service(name: str, **secrets: Any) -> ServiceDefinition:
    env = {
        secret: {"secret": True, "description": f"What {secret} is for", **more}
        for secret, more in secrets.items()
    }
    return ServiceDefinition(name=name, description=name, env_vars=env)


SERVICES = [
    _service("db", DB_PASSWORD={"rotate": "restart"}, HASH={"rotate": {"refuse": "rows need it"}}),
    _service("charts", CHARTS_PASSWORD={"rotate": "restart"}),
    _service("proxy", CLIENT_SECRET={"generate": False}),
]


class Stack:
    """Containers that all run, and fail to start when the test says so."""

    def __init__(self, *_args: Any) -> None:
        self.recreated: list[list[str]] = []
        self.fails: list[list[str]] = []

    def running_services(self) -> tuple[str, ...]:
        return ("charts", "db", "proxy", "worker")

    def restarting_services(self) -> tuple[str, ...]:
        return ()

    def recreate(self, services: list[str]) -> None:
        self.recreated.append(list(services))

    def wait_healthy(self, services: list[str], timeout: float) -> list[str]:
        return self.fails.pop(0) if timeout and self.fails else []


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".gitignore").write_text(SHARED_LAYOUT_MARKER + "\n*\n")
    (phlo_dir / "docker-compose.yml").write_text(yaml.safe_dump(COMPOSE))
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    values = {"DB_PASSWORD": "a", "CHARTS_PASSWORD": "b", "HASH": "c", "CLIENT_SECRET": ""}
    store.write_project_secrets(phlo_dir, {**values, "MY_KEY": "hidden"}, encrypt=False)
    set_secret_ages(phlo_dir, {"MY_KEY": LONG_AGO, "HASH": None})
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(rotation, "installed_services", lambda _root: SERVICES)
    monkeypatch.setattr(secret_overview, "_descriptions", lambda: {"HASH": "Hashes rows"})
    return tmp_path


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch) -> Stack:
    stack = Stack()
    monkeypatch.setattr(rotation, "ComposeStack", lambda *_args: stack)
    monkeypatch.setattr(rotation, "RotationStack", lambda *_args: stack)
    return stack


def _run(*arguments: str, input: str | None = None):
    return CliRunner().invoke(cli, ["secrets", *arguments], input=input)


def _details() -> dict[str, Any]:
    result = _run("list", "--details", "--json")
    assert result.exit_code == 0, result.output
    assert "hidden" not in result.output
    return json.loads(result.stdout)["data"]


def test_the_readers_are_those_that_get_the_secret(project: Path) -> None:
    readers = readers_of_containers(project, SERVICES)
    # A job that only prepares something is not one of them.
    assert readers.of("DB_PASSWORD") == ["charts", "db"]
    assert readers.of("CHARTS_PASSWORD") == ["charts"]
    # Nothing names it, so it is for the project's own code.
    assert readers.of("MY_KEY") == ["worker"]
    assert readers.of_any(["CHARTS_PASSWORD"]) == {"charts", "worker"}
    # Compose reads this layer too.
    (project / ".phlo" / "compose.local.yaml").write_text(
        "services: {proxy: {environment: {KEY: '${CHARTS_PASSWORD}'}}}"
    )
    assert readers_of_containers(project, SERVICES).of("CHARTS_PASSWORD") == ["charts", "proxy"]


def test_each_secret_says_what_it_is_for_and_never_its_value(project: Path, stack: Stack) -> None:
    found = _details()
    assert found["kept"]["form"] == "plaintext"
    secrets = {secret["name"]: secret for secret in found["secrets"]}
    assert secrets["DB_PASSWORD"]["made_by"] == "phlo"
    assert secrets["DB_PASSWORD"]["swap"] == "yes"
    assert secrets["DB_PASSWORD"]["used_by"] == ["charts", "db"]
    assert (secrets["HASH"]["swap"], secrets["HASH"]["why_not"]) == ("no", "rows need it")
    assert (secrets["HASH"]["description"], secrets["HASH"]["changed_at"]) == ("Hashes rows", None)
    assert (secrets["MY_KEY"]["made_by"], secrets["MY_KEY"]["changed_at"]) == ("you", LONG_AGO)
    assert not secrets["CLIENT_SECRET"]["has_value"]
    assert "MY_KEY" in _run("list", "--details").output


def test_containers_that_do_not_answer_leave_the_rest_to_see(
    project: Path, stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse() -> tuple[str, ...]:
        raise OSError("no engine")

    monkeypatch.setattr(stack, "running_services", refuse)
    assert len(_details()["secrets"]) == 5


def test_a_swap_replaces_only_what_reads_the_secret(project: Path, stack: Stack) -> None:
    plan = rotation.plan_rotation(project, ["CHARTS_PASSWORD"], environ={})
    assert plan.running == ("charts", "worker")


def test_a_new_key_reaches_what_runs_the_code(project: Path, stack: Stack) -> None:
    result = _run("set", "GITHUB_TOKEN", "--stdin", "--apply", "--json", input="new\n")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["restarted"] == ["worker"]
    assert store.read_project_secrets(project / ".phlo")["GITHUB_TOKEN"] == "new"


def test_a_key_that_breaks_a_service_is_taken_back(project: Path, stack: Stack) -> None:
    stack.fails = [["worker"]]
    result = _run("set", "MY_KEY", "--stdin", "--apply", input="wrong\n")
    assert result.exit_code != 0
    assert "worker did not become healthy" in result.output
    assert "The old value is back" in result.output
    assert store.read_project_secrets(project / ".phlo")["MY_KEY"] == "hidden"
    assert secret_ages(project / ".phlo")["MY_KEY"] == LONG_AGO
    assert stack.recreated == [["worker"], ["worker"]]


def test_removing_one_restarts_what_read_it(project: Path, stack: Stack) -> None:
    result = _run("unset", "MY_KEY", "--yes", "--apply", "--json")
    assert result.exit_code == 0, result.output
    assert "MY_KEY" not in store.read_project_secrets(project / ".phlo")
    assert stack.recreated == [["worker"]]


def test_phlo_changes_its_own_passwords_itself(project: Path, stack: Stack) -> None:
    result = _run("set", "DB_PASSWORD", "--stdin", "--apply", input="mine\n")
    assert result.exit_code != 0
    assert "phlo secrets rotate DB_PASSWORD" in result.output
    assert store.read_project_secrets(project / ".phlo")["DB_PASSWORD"] == "a"


@pytest.mark.parametrize(
    ("name", "refused"),
    [
        ("GITHUB_TOKEN", False),
        ("LDAP_PASSWORD", False),
        ("DOCKER_PASSWORD", False),
        ("PATH", True),
        ("LD_PRELOAD", True),
        ("DOCKER_HOST", True),
        ("COMPOSE_FILE", True),
        ("PYTHONPATH", True),
        ("GIT_SSH_COMMAND", True),
        ("https_proxy", True),
        ("1A", True),
        ("A-B", True),
    ],
)
def test_a_key_cannot_have_a_name_that_steers_programs(name: str, refused: bool) -> None:
    assert (secret_change.refused_name(name) is not None) is refused


def test_a_name_that_steers_programs_is_refused_with_or_without_apply(project: Path) -> None:
    for more in ([], ["--apply"]):
        result = _run("set", "LD_PRELOAD", "x", *more)
        assert result.exit_code == 1
        assert "decides how programs run" in result.output
    assert "LD_PRELOAD" not in store.read_project_secrets(project / ".phlo")


def test_a_secret_for_a_service_that_is_not_here_is_left_out(
    project: Path, stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = [
        _service(
            "db",
            DB_PASSWORD={"rotate": "restart", "only_with": "charts"},
            HASH={"rotate": "restart", "only_with": "trino"},
        ),
        *SERVICES[1:],
    ]
    monkeypatch.setattr(rotation, "installed_services", lambda _root: services)
    names = [secret["name"] for secret in _details()["secrets"]]
    assert "DB_PASSWORD" in names and "MY_KEY" in names
    assert "HASH" not in names


def test_the_vaults_are_those_that_installed_packages_bring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def backend(name: str, load: Any) -> Any:
        return SimpleNamespace(name=name, load=load)

    def broken() -> None:
        raise ImportError("half installed")

    def vaults() -> list[str]:
        return secret_overview.where_kept(tmp_path / ".phlo")["vaults"]

    installed: list[Any] = []
    monkeypatch.setattr(secret_overview, "entry_points", lambda group: installed)
    assert vaults() == []
    installed += [
        backend("shed", lambda: lambda: SimpleNamespace(metadata={"compatible": ["The Shed"]})),
        backend("attic", lambda: SimpleNamespace(read=None)),
        backend("broken", broken),
    ]
    assert vaults() == ["attic", "The Shed"]
