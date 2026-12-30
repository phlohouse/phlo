"""``phlo share``: what it changes, in which order, and what it puts back."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner, Result

from phlo import sharing as shares
from phlo.capabilities.private_networks import NetworkHere, NotJoinedError, PrivateNetworkError
from phlo.cli.commands.services import processes
from phlo.cli.commands.share import share_group
from phlo.config.project import clear_config_cache
from phlo.config.sharing import RECORD, shared
from phlo.infrastructure.sign_in import NO_AUTH_AUTHENTICATION
from phlo.rbac.config import RBACConfigLoader

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

SETTINGS = {
    "name": "shop",
    "services": {"enabled": ["observatory"]},
    "infrastructure": {"container_backend": "none"},
    "authentication": NO_AUTH_AUTHENTICATION,
    "api": {"authorization": {"backend": "default", "mode": "required"}},
}
MANAGE = {
    "policy_id": "admin",
    "effect": "allow",
    "principal": {"roles": ["admin"]},
    "action": "*",
    "resource": {"type": "*", "id_pattern": "*"},
}


class Network:
    """A private network that writes down what happened."""

    title = "Fake"

    def __init__(self, happened: list[str]) -> None:
        self.happened = happened
        self.owner: str | None = "ana@example.com"
        self.served: dict[int, dict[str, str]] = {}
        self.fails: bool | str = False

    def with_options(self, options: Mapping[str, str]) -> Network:
        if set(options) - {"socket"}:
            raise PrivateNetworkError("no such option")
        return self

    def here(self) -> NetworkHere:
        return NetworkHere("shop.example.net", self.owner)

    def published(self) -> dict[int, dict[str, str]]:
        return self.served

    def publish(self, port: int, targets: Mapping[str, str]) -> None:
        self.happened.append("publish")
        self.served.setdefault(port, {}).update(targets)
        if self.fails:
            self.fails = self.fails != "once"
            raise PrivateNetworkError("It said no.")

    def withdraw(self, port: int, paths: tuple[str, ...]) -> None:
        self.happened.append("withdraw")
        if self.fails == "withdraw":
            raise PrivateNetworkError("It is away.")
        for path in paths:
            self.served.get(port, {}).pop(path, None)


@pytest.fixture
def happened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    happened: list[str] = []
    monkeypatch.setattr(processes, "running", lambda _root: ["observatory", "phlo-api"])
    monkeypatch.setattr(processes, "restart", lambda names: happened.append(f"restart {names[0]}"))
    return happened


@pytest.fixture
def network(happened: list[str], monkeypatch: pytest.MonkeyPatch) -> Network:
    network = Network(happened)
    monkeypatch.setattr(shares, "networks", lambda: {"fake": network})
    return network


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _settings(tmp_path, {})
    (tmp_path / "access").mkdir()
    (tmp_path / "access/policies.yaml").write_text(json.dumps({"policies": [MANAGE]}), "utf-8")
    (tmp_path / "access/roles.yaml").write_text(
        "# Who is who.\nsubjects:\n  users:\n    dev_user:\n    - admin\n", "utf-8"
    )
    return tmp_path


def _settings(root: Path, changes: dict) -> None:
    (root / "phlo.yaml").write_text(json.dumps(SETTINGS | changes), "utf-8")
    clear_config_cache()


def _run(*arguments: str) -> Result:
    return CliRunner().invoke(share_group, arguments)


def _roles(root: Path) -> dict[str, list[str]]:
    return RBACConfigLoader(root).load().roles.subjects.users


def test_it_asks_everyone_who_they_are_before_anyone_can_come(
    root: Path, network: Network, happened: list[str]
) -> None:
    result = _run("on", "--yes")
    assert result.exit_code == 0, result.output
    assert "https://shop.example.net" in result.output
    assert happened == ["restart phlo-api", "publish"]
    sharing = shared(root)
    assert sharing is not None
    assert network.served[443] == {
        "/": "http://127.0.0.1:3001",
        "/phlo-sign-in": f"http://127.0.0.1:4000{sharing.door}",
    }
    # Whose computer this is becomes administrator, and the file keeps its comment.
    assert _roles(root) == {"dev_user": ["admin"], "ana@example.com": ["admin"]}
    assert "# Who is who." in (root / "access/roles.yaml").read_text("utf-8")
    # Once more, people stay signed in.
    assert _run("on", "--yes").exit_code == 0
    assert shared(root) == sharing
    # At another port the first address is closed.
    assert _run("on", "--yes", "--https-port", "8443").exit_code == 0
    assert network.served[443] == {} and "/" in network.served[8443]


def test_off_closes_the_address_first(root: Path, network: Network, happened: list[str]) -> None:
    _run("on", "--yes")
    happened.clear()
    result = _run("off", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["shared"] is False
    assert happened == ["withdraw", "restart phlo-api"]
    assert shared(root) is None and network.served[443] == {}
    assert _run("off").output == "Observatory was not shared.\n"
    assert len(happened) == 2


def test_off_keeps_asking_when_the_address_cannot_be_closed(root: Path, network: Network) -> None:
    _run("on", "--yes")
    network.fails = "withdraw"
    result = _run("off")
    assert result.exit_code == 1 and "still asks people who they are" in result.output
    assert shared(root) is not None


def test_a_failure_puts_everything_back(root: Path, network: Network, happened: list[str]) -> None:
    network.fails = True
    before = (root / "access/roles.yaml").read_text("utf-8")
    result = _run("on", "--yes")
    assert result.exit_code == 1 and "It said no. Nothing is shared." in result.output
    assert (root / "access/roles.yaml").read_text("utf-8") == before
    assert shared(root) is None and network.served[443] == {}
    assert happened == ["restart phlo-api", "publish", "withdraw", "restart phlo-api"]


@pytest.mark.parametrize("port", ["443", "8443"])
def test_a_failed_change_leaves_the_address_as_it_was(
    root: Path, network: Network, port: str
) -> None:
    _run("on", "--yes")
    sharing, served = shared(root), dict(network.served[443])
    network.fails = "once"
    result = _run("on", "--yes", "--https-port", port)
    assert result.exit_code == 1
    assert "It said no. Observatory is still shared at https://shop.example.net." in result.output
    assert shared(root) == sharing and network.served[443] == served
    assert not network.served.get(8443)
    # Nor does it claim that, when it could not put it back.
    network.fails = True
    result = _run("on", "--yes", "--https-port", port)
    assert "Some changes could not be undone" in result.output
    assert shared(root) == sharing


@pytest.mark.parametrize("command", [("off",), ("on", "--yes")])
def test_a_damaged_file_can_be_repaired(
    root: Path, network: Network, command: tuple[str, ...]
) -> None:
    _run("on", "--yes")
    (root / RECORD).write_text("{", "utf-8")
    assert "phlo share off" in _run("status").output
    if command[0] == "on":
        network.fails = True
        assert _run(*command).exit_code == 1
        # The API keeps asking people who they are.
        assert (root / RECORD).exists()
        (root / RECORD).write_text("{", "utf-8")
        network.fails = False
    assert _run(*command).exit_code == 0
    assert (shared(root) is None) == (command[0] == "off")
    assert bool(network.served[443]) == (command[0] == "on")


def test_who_becomes_administrator(root: Path, network: Network) -> None:
    network.owner = None
    result = _run("on", "--yes")
    assert result.exit_code == 1 and "--admin NAME" in result.output
    assert _run("on", "--yes", "--admin", "dev_user").exit_code == 1
    assert _run("on", "--yes", "--admin", "bo@example.com").exit_code == 0
    # A project that has one needs no other.
    network.owner = "ana@example.com"
    assert _run("on", "--yes").exit_code == 0
    assert _roles(root) == {"dev_user": ["admin"], "bo@example.com": ["admin"]}


@pytest.mark.usefixtures("network")
def test_nothing_changes_without_a_yes(root: Path, happened: list[str]) -> None:
    result = _run("on")
    assert result.exit_code == 2 and "Administrator: ana@example.com" in result.output
    assert not happened and shared(root) is None


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"infrastructure": {"container_backend": "docker"}}, "phlo services init --auth"),
        ({"services": {"enabled": []}}, "phlo services add observatory"),
        ({"authentication": {"provider": "jwt"}}, "already has a sign-in"),
        ({"api": {}}, "does not check what people may do"),
    ],
)
@pytest.mark.usefixtures("network")
def test_a_project_that_it_is_not_for_is_told_why(root: Path, changes: dict, said: str) -> None:
    _settings(root, changes)
    result = _run("on", "--yes")
    assert result.exit_code == 1 and said in result.output


@pytest.mark.parametrize(
    "served",
    [{"/": "http://127.0.0.1:8080"}, {"/": "http://127.0.0.1:3002", "/phlo-sign-in": "x"}],
)
@pytest.mark.usefixtures("root")
def test_what_the_address_has_already_stays(network: Network, served: dict[str, str]) -> None:
    network.served = {443: dict(served)}
    result = _run("on", "--yes")
    assert result.exit_code == 1 and "--https-port 8443" in result.output
    assert network.served == {443: served}


@pytest.mark.usefixtures("root", "network")
def test_a_wrong_network_or_option_is_named() -> None:
    assert "Installed: fake" in _run("on", "other", "--yes").output
    assert "no such option" in _run("on", "--yes", "--set", "color=red").output
    assert "is not KEY=VALUE" in _run("on", "--yes", "--set", "socket").output


def test_status_says_who_may_come_and_what_is_wrong(root: Path, network: Network) -> None:
    assert "is not shared" in _run("status").output
    _run("on", "--yes")
    said = json.loads(_run("status", "--json").stdout)["data"]
    assert said["problem"] is None and said["people"] == {"ana@example.com": ["admin"]}
    network.served[443].pop("/")
    assert "no longer leads to Observatory" in _run("status").output
    network.served[443]["/"] = "http://127.0.0.1:3001"
    shares.forget(root)
    left = _run("status")
    assert left.exit_code == 1 and "phlo share off" in left.output
    assert _run("off").exit_code == 0 and network.served[443] == {}


class OnAMachine(Network):
    """A network whose program phlo runs."""

    def __init__(self, happened: list[str]) -> None:
        super().__init__(happened)
        self.refuses = False

    def bring(self, folder: Path, _progress: Callable[[str], None]) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.happened.append("bring")

    def join(self, name: str, show: Callable[[str], None]) -> None:
        self.happened.append(f"join as {name}")
        show("https://login.example.net/1")
        if self.refuses:
            raise PrivateNetworkError("Nobody agreed.")

    def stop(self, _folder: Path) -> None:
        self.happened.append("stop")


def test_on_a_machine_of_phlos_own_it_brings_the_network(
    tmp_path: Path, happened: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.hosting import machine

    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(root))
    plan = {"provider": "fly", "name": "shop-1a2b3c", "region": "lhr", "size": "small"}
    _settings(root, {"host": plan})
    (root / machine.MARK).parent.mkdir(parents=True)
    (root / machine.MARK).touch()
    (root / "access").mkdir()
    (root / "access/policies.yaml").write_text(json.dumps({"policies": [MANAGE]}), "utf-8")
    (root / "access/roles.yaml").write_text("subjects: {users: {}}\n", "utf-8")
    network = OnAMachine(happened)
    monkeypatch.setattr(shares, "networks", lambda: {"fake": network})

    network.refuses = True
    result = _run("on", "--yes")
    assert result.exit_code != 0 and "Nobody agreed" in result.output
    # What is not shared needs no network.
    assert happened == ["bring", "join as shop-1a2b3c", "stop"]
    assert _run("off").exit_code == 0
    assert happened == ["bring", "join as shop-1a2b3c", "stop", "stop"]

    network.refuses = False
    happened.clear()
    result = _run("on", "--yes")
    assert result.exit_code == 0, result.output
    assert "https://login.example.net/1" in result.output
    assert "while the machine sleeps" in result.output
    assert happened == ["bring", "join as shop-1a2b3c", "restart phlo-api", "publish"]

    monkeypatch.setattr(network, "here", _not_joined)
    said = _run("status")
    assert "no longer in your private network" in said.output, said.output
    monkeypatch.undo()
    monkeypatch.chdir(root)
    monkeypatch.setattr(shares, "networks", lambda: {"fake": network})
    monkeypatch.setattr(processes, "running", lambda _root: [])
    happened.clear()
    assert _run("off").exit_code == 0
    assert happened == ["bring", "withdraw", "stop"] and shared(root) is None


def _not_joined() -> NetworkHere:
    raise NotJoinedError("gone")
