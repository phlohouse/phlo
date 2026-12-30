"""`phlo assistant` sets a model up, and changes the settings only once it has answered."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from click.testing import CliRunner, Result

from phlo.assistant import CHAT_KEY, KEY
from phlo.capabilities.model_providers import (
    ModelAnswer,
    ModelEndpoint,
    ModelQuestion,
    ModelTurn,
    ModelUnavailable,
)
from phlo.capabilities.model_servers import LocalModel, ServerTooOldError
from phlo.cli.commands import assistant as command
from phlo.cli.commands import assistant_server as servers
from phlo.config.project_secrets import read_project_secrets

if TYPE_CHECKING:
    from pathlib import Path

SMALL = LocalModel("small", "Small", "For DuckDB.", 5_000_000_000, 1, engines=("duckdb",))
LARGE = LocalModel("large", "Large", "For all.", 6_000_000_000, 1)
OWN, THEIRS = "http://localhost:11435", "http://localhost:11434"


class Server:
    """A model server, with or without a copy that someone runs here."""

    title, service, port_setting = "Models", "models", "MODELS_PORT"
    port, stack_address, models = 11435, "http://models:11434", (SMALL, LARGE)

    def __init__(self, folder: Path) -> None:
        self.model_folder = folder
        self.theirs = False
        self.up: set[str] = set()
        self.downloaded: set[str] = set()
        self.too_old = False
        self.happened: list[str] = []

    def running(self) -> str | None:
        return THEIRS if self.theirs else None

    def answers(self, address: str) -> bool:
        return address in self.up

    def program(self) -> Path | None:
        return None

    def program_bytes(self) -> int:
        return 200_000_000

    def get_program(self, progress: Any) -> Path:
        progress("Getting the program")
        return self.model_folder

    def has(self, _address: str, model: str) -> bool:
        return model in self.downloaded

    def keeps(self, model: str) -> bool:
        return model in self.downloaded

    def get(self, address: str, model: str, _progress: Any) -> None:
        if self.too_old and address == THEIRS:
            raise ServerTooOldError("The one on this computer is too old.")
        self.happened.append(f"get {model} at {address}")
        self.downloaded.add(model)

    def reads(self, _address: str, model: str, tokens: int, _progress: Any) -> str:
        self.downloaded.add(f"{model}-{tokens}")
        return f"{model}-{tokens}"

    def delete(self, _address: str, model: str) -> None:
        self.downloaded -= {model, model.rpartition("-")[0]}


class Provider:
    """Answers, unless its key is wrong."""

    def __init__(self, title: str, address: str | None) -> None:
        self.title, self.address = title, address
        self.needs_key = address is not None
        self.asked: list[tuple[ModelEndpoint, ModelQuestion]] = []
        self.silent = False

    async def models(self, endpoint: ModelEndpoint) -> list[str]:
        if endpoint.key != "good":
            raise ModelUnavailable("The key is wrong.")
        return ["m-large", "m-small-2", "m-small-1"]

    async def ask(self, endpoint: ModelEndpoint, question: ModelQuestion, _on: Any) -> ModelAnswer:
        self.asked.append((endpoint, question))
        if self.silent or (self.address and endpoint.key != "good"):
            raise ModelUnavailable("It does not answer.")
        return ModelAnswer(ModelTurn("model", "Yes"))


class Shop:
    """A project without containers, whose services only exist here."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.server = Server(root / "models")
        self.own = Provider("Your own server", None)
        self.one = Provider("One", "https://one.example/v1")
        self.two = Provider("Two", "https://two.example/v1")

    @property
    def settings(self) -> dict[str, Any]:
        return yaml.safe_load((self.root / "phlo.yaml").read_text()).get("assistant") or {}

    @property
    def secrets(self) -> dict[str, str]:
        found = read_project_secrets(self.root / ".phlo")
        return {name: found[name] for name in (KEY, CHAT_KEY) if found.get(name)}


def run(*words: str, typed: str | None = None) -> Result:
    return CliRunner().invoke(command.assistant_group, list(words), input=typed)


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shop:
    found = Shop(tmp_path)
    monkeypatch.chdir(tmp_path)
    for name in (KEY, CHAT_KEY, "PHLO_HOST_ADDRESS"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "phlo.yaml").write_text(
        "# My shop\nname: shop\ninfrastructure: {container_backend: none}\n"
    )

    def spec(name: str, provider: Provider, **more: str) -> SimpleNamespace:
        return SimpleNamespace(
            name=name, provider=provider, **{"key_page": "", "suggests": ""} | more
        )

    specs = [
        spec("own", found.own),
        spec("one", found.one, suggests="m-small", key_page="https://one.example/keys"),
        spec("two", found.two),
    ]
    monkeypatch.setattr(command, "installed_providers", lambda: specs)
    monkeypatch.setattr("phlo.assistant.installed_providers", lambda: specs)
    monkeypatch.setattr(servers, "_servers", lambda: [found.server])
    monkeypatch.setattr(servers, "suggested", lambda _root, _server: SMALL)

    def add(root: Path, server: Server) -> servers.Place:
        address = OWN
        server.happened.append("add")
        server.up.add(address)
        return servers.Place(address, address, ours=True, before=object())

    monkeypatch.setattr(servers, "add", add)
    monkeypatch.setattr(servers, "undo", lambda place: found.server.happened.append("undo"))
    monkeypatch.setattr(servers, "retire", lambda _root: found.server.happened.append("retire"))
    return found


def test_a_model_here_is_got_tried_and_then_written_down(shop: Shop) -> None:
    result = run("use", "here", "--yes", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["model"] == "small-16384"
    assert shop.server.happened == ["add", f"get small at {OWN}"]
    [(endpoint, question)] = shop.own.asked
    assert (endpoint.address, question.model, question.tools) == (f"{OWN}/v1", "small-16384", [])
    assert shop.settings == {
        "enabled": True,
        "provider": "own",
        "address": f"{OWN}/v1",
        "model": "small-16384",
    }
    # Only its own lines change.
    assert (shop.root / "phlo.yaml").read_text().startswith("# My shop\nname: shop\n")


def test_it_says_what_it_downloads_and_asks_first(shop: Shop) -> None:
    result = run("use", "here")
    assert result.exit_code != 0
    assert "This downloads Models (" in result.stdout + result.stderr
    assert (shop.server.happened, shop.settings) == ([], {})


def test_a_server_that_runs_here_is_used(shop: Shop) -> None:
    shop.server.theirs = True
    shop.server.downloaded = {"small"}
    assert run("use", "here", "--yes").exit_code == 0
    assert shop.server.happened == []
    assert shop.settings["address"] == f"{THEIRS}/v1"


def test_beside_one_that_is_too_old_phlo_runs_its_own(shop: Shop) -> None:
    shop.server.theirs = shop.server.too_old = True
    result = run("use", "here", "--yes")
    assert "phlo runs its own beside it" in result.output
    assert shop.settings["address"] == f"{OWN}/v1"


def test_a_model_that_does_not_answer_changes_nothing(shop: Shop) -> None:
    shop.own.silent = True
    before = (shop.root / "phlo.yaml").read_text()
    result = run("use", "here", "--yes")
    assert result.exit_code == 1
    assert "The settings did not change" in result.stderr
    assert shop.server.happened[-1] == "undo"
    assert (shop.root / "phlo.yaml").read_text() == before


def test_a_disk_that_is_too_small_is_known_before_the_download(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(servers, "_free", lambda _folder: 1_000_000_000)
    result = run("use", "here", "--yes")
    assert result.exit_code == 1
    assert "disk space" in result.stderr
    assert shop.server.happened == []


def test_a_model_over_the_internet_is_not_on_this_computer(shop: Shop) -> None:
    result = run("use", "here", "--model", "huge:cloud", "--yes")
    assert "answers over the internet" in result.stderr
    assert shop.server.happened == []


def test_a_company_does_everything_with_one_key(shop: Shop) -> None:
    result = run("use", "one", "--stdin", typed="good\n")
    assert result.exit_code == 0, result.output
    # The newest of the one that it suggests.
    assert shop.settings == {"enabled": True, "provider": "one", "model": "m-small-2"}
    assert shop.secrets == {KEY: "good"}
    assert "retire" in shop.server.happened
    assert "good" not in result.output
    # A model that takes no tools would be of no use in the chat.
    assert shop.one.asked[0][1].tools


def test_the_chat_beside_a_model_here_and_back(shop: Shop) -> None:
    assert run("use", "here", "--yes").exit_code == 0
    result = run("chat", "one", "--stdin", "--json", typed="good\n")
    assert json.loads(result.stdout)["data"]["model"] == "m-small-2"
    assert (shop.settings["chat_provider"], shop.settings["chat_model"]) == ("one", "m-small-2")
    assert shop.settings["model"] == "small-16384"
    assert shop.secrets == {CHAT_KEY: "good"}

    # The key that the project has will do, also for everything.
    assert run("use", "one", "--model", "m-large").exit_code == 0
    assert shop.secrets == {KEY: "good"}
    assert run("chat", "none").exit_code == 1
    assert run("use", "here", "--yes").exit_code == 0
    assert shop.secrets == {CHAT_KEY: "good"}
    assert run("chat", "none").exit_code == 0
    assert "chat_provider" not in shop.settings
    assert shop.secrets == {}


@pytest.mark.parametrize("words", [("use", "one"), ("chat", "one"), ("models", "one")])
def test_a_wrong_key_changes_nothing(shop: Shop, words: tuple[str, ...]) -> None:
    assert run("use", "here", "--yes").exit_code == 0
    before = shop.settings
    result = run(*words, "--stdin", typed="a-bad-key\n")
    assert result.exit_code == 1
    assert "The key is wrong" in result.stderr
    assert "a-bad-key" not in result.output
    assert (shop.settings, shop.secrets) == (before, {})


def test_without_a_terminal_it_names_what_is_missing(shop: Shop) -> None:
    assert "--stdin" in run("use", "one").stderr
    # Two suggests no model.
    assert "--model" in run("use", "two", "--stdin", typed="good").stderr
    result = run("use", "three")
    assert "Choose here, one, two" in result.stderr
    assert shop.settings == {}


def test_a_chat_needs_someone_who_writes_sql(shop: Shop) -> None:
    result = run("chat", "one", "--stdin", typed="good")
    assert "choose who writes SQL and drafts first" in result.stderr


def test_a_key_of_the_terminal_would_win(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(KEY, "another")
    result = run("use", "one", "--stdin", typed="good")
    assert f"unset {KEY}" in result.stderr
    assert shop.secrets == {}


def test_the_models_that_a_key_opens(shop: Shop) -> None:
    result = run("models", "one", "--stdin", "--json", typed="good")
    assert json.loads(result.stdout)["data"] == {
        "models": ["m-large", "m-small-2", "m-small-1"],
        "suggests": "m-small-2",
    }
    assert run("models", "one", "--stdin", typed="good").stdout.split() == [
        "m-large",
        "m-small-2",
        "m-small-1",
    ]
    assert shop.secrets == {}


def test_what_can_be_chosen_and_what_is(shop: Shop) -> None:
    off = json.loads(run("show", "--json").stdout)["data"]
    assert (off["enabled"], off["writer"], off["here"]["suggests"]) == (False, None, "small")
    assert off["here"]["program_bytes"] == 200_000_000
    assert [one["has_key"] for one in off["companies"]] == [False, False]
    assert "phlo assistant use here" in run("show").stdout

    run("use", "here", "--yes")
    assert "nobody, because it needs a company" in run("show").stdout
    run("chat", "one", "--stdin", typed="good")
    on = json.loads(run("show", "--json").stdout)["data"]
    assert (on["writer"]["model"], on["chat"]["provider"]) == ("small-16384", "one")
    assert [one["has_key"] for one in on["companies"]] == [True, False]
    assert "The chat: m-small-2, from One" in run("show").stdout


def test_on_without_an_answer_is_not_called_off(shop: Shop) -> None:
    (shop.root / "phlo.yaml").write_text("assistant: {enabled: true, provider: one, model: m}\n")
    assert "Ask phlo is on, but cannot answer" in run("show").stdout
    assert json.loads(run("show", "--json").stdout)["data"]["enabled"] is True


def test_what_is_here_is_known_while_no_server_runs(shop: Shop) -> None:
    shop.server.downloaded = {"small"}
    here = json.loads(run("show", "--json").stdout)["data"]["here"]
    assert (here["model_here"], here["model_bytes"]) == (True, 0)
    assert [one["here"] for one in here["models"]] == [True, False]


def test_off_keeps_the_settings_and_can_delete_the_model(shop: Shop) -> None:
    shop.server.theirs = True
    run("use", "here", "--yes")
    result = run("off", "--delete-model")
    assert "The model is deleted" in result.output
    assert shop.server.downloaded == set()
    assert shop.settings["enabled"] is False
    assert shop.settings["model"] == "small-16384"
    assert "There was no model on this computer to delete" in run("off", "--delete-model").output


def test_outside_a_project_it_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert "no phlo project here" in run("off").stderr
