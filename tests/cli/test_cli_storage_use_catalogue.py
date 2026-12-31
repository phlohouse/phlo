"""`phlo storage use SERVICE` moves the catalogue in an order that a failure cannot spoil."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner, Result

from phlo.capabilities.interfaces import (
    CatalogueHome,
    CatalogueMoveError,
    CatalogueService,
    HostedCatalogue,
)
from phlo.cli.commands import storage, storage_use_catalogue
from phlo.config.project_secrets import read_project_secrets, update_project_secrets

THERE = "the Attic database shop"
# One that no package of phlo has.
ATTIC = CatalogueService(
    name="attic",
    title="The Attic",
    token_help="Ask in the attic.",
    changes=("Queries climb the stairs.",),
)


class Store:
    """A table store whose catalogue The Attic can keep."""

    def __init__(self) -> None:
        self.happened: list[str] = []
        self.fails: dict[str, Exception] = {}
        self.asked: HostedCatalogue | None = None
        self.home: CatalogueHome | None = None
        self.source, self.target = "catalog.sqlite", THERE

    def _do(self, what: str) -> None:
        self.happened.append(what)
        if what in self.fails:
            raise self.fails[what]

    def catalogue_services(self) -> tuple[CatalogueService, ...]:
        return (ATTIC,)

    def catalogue_home(self) -> CatalogueHome | None:
        return self.home

    def plan_catalogue_move(self, to: HostedCatalogue | None) -> Store:
        self.asked = to
        self.settings = {"LAKE_CATALOGUE": f"attic:{to.database}" if to else None}
        self.secrets = {"LAKE_TOKEN": to.token if to else None}
        if to is None:
            self.source, self.target = self.target, self.source
        return self

    def check(self) -> None:
        self._do("check")

    def copy(self) -> None:
        self._do("copy")

    def try_tables(self) -> int:
        self._do("read")
        return 7

    def abandon(self) -> None:
        self._do("abandon")

    def finish(self) -> None:
        self._do("finish")


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Store:
    found = Store()
    monkeypatch.chdir(tmp_path)
    config = {
        "name": "My Shop",
        "infrastructure": {"container_backend": "none"},
        "env": {"OTHER": 1},
    }
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump(config))
    monkeypatch.setattr(storage_use_catalogue, "table_store", lambda: ("loft", found))
    monkeypatch.setattr(storage_use_catalogue, "_movable_stores", lambda: {"loft": found})
    for name in ("LAKE_CATALOGUE", "LAKE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    return found


def _use(*words: str, typed: str = "the-token\n") -> Result:
    return CliRunner().invoke(storage.storage_group, ["use", "attic", *words], input=typed)


def _settings() -> dict[str, object]:
    return yaml.safe_load(Path("phlo.yaml").read_text()).get("env")


def _secrets() -> dict[str, str]:
    return read_project_secrets(Path.cwd() / ".phlo")


def test_the_settings_change_once_every_table_was_read_there(store: Store) -> None:
    result = _use("--stdin", "--yes", "--json")
    assert result.exit_code == 0, result.output
    assert store.happened == ["check", "copy", "read", "finish"]
    assert store.asked == HostedCatalogue("attic", "my_shop", "the-token", share_files=True)
    assert _settings() == {"OTHER": 1, "LAKE_CATALOGUE": "attic:my_shop"}
    assert _secrets() == {"LAKE_TOKEN": "the-token"}
    data = json.loads(result.stdout)["data"]
    assert (data["moved"], data["to"], data["tables"]) == (True, THERE, 7)
    assert "the-token" not in result.output

    assert _use("--back", "--yes").exit_code == 0
    assert (store.asked, _settings(), _secrets()) == (None, {"OTHER": 1}, {})


def test_it_says_what_the_service_gets_before_it_asks(store: Store) -> None:
    shared = _use("--stdin")
    assert "Queries climb the stairs." in shared.output
    assert "and the bucket's keys" in shared.output and "--yes" in shared.output
    assert "bucket's keys" not in _use("--stdin", "--keep-keys").output
    assert store.asked is not None and not store.asked.share_files
    assert "copy" not in store.happened


def test_a_new_token_is_for_the_database_that_is_used(store: Store) -> None:
    store.home = CatalogueHome("attic", "other_name", "there")
    assert _use("--stdin", "--check").exit_code == 0
    assert store.asked is not None and store.asked.database == "other_name"


def test_a_check_moves_nothing(store: Store) -> None:
    result = _use("--stdin", "--check", "--database", "shop")
    assert (result.exit_code, store.happened) == (0, ["check"])
    assert "The Attic database shop works, and nothing was moved" in result.output


@pytest.mark.parametrize("step", ["copy", "read"])
def test_a_move_that_fails_is_undone(store: Store, step: str) -> None:
    store.fails[step] = CatalogueMoveError("raw.orders could not be read there")
    before = Path("phlo.yaml").read_text()
    result = _use("--stdin", "--yes")
    assert result.exit_code == 1
    assert "could not be read there" in result.output and "Nothing changed" in result.output
    assert store.happened[-1] == "abandon"
    assert Path("phlo.yaml").read_text() == before and _secrets() == {}


def test_settings_that_do_not_take_undo_the_move_too(store: Store) -> None:
    update_project_secrets(Path.cwd() / ".phlo", {"LAKE_CATALOGUE": "elsewhere"})
    result = _use("--stdin", "--yes")
    assert result.exit_code == 1 and "LAKE_CATALOGUE has another value" in result.output
    assert store.happened[-1] == "abandon" and _settings() == {"OTHER": 1}


def test_trouble_with_the_undoing_does_not_hide_why(store: Store) -> None:
    store.fails = {"read": CatalogueMoveError("The why"), "abandon": OSError("gone")}
    result = _use("--stdin", "--yes")
    assert "The why" in result.output and "could not be removed" in result.output


@pytest.mark.parametrize(
    ("words", "typed", "said"),
    [
        (("--stdin",), "\n", "No access token"),
        (("--back", "--database", "x"), "", "--back takes no"),
    ],
)
def test_what_is_missing_or_wrong_is_said_first(
    store: Store, words: tuple[str, ...], typed: str, said: str
) -> None:
    result = _use(*words, typed=typed)
    assert result.exit_code != 0 and said in result.output and store.happened == []


def test_another_table_store_says_where_it_works(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(storage_use_catalogue, "table_store", lambda: ("iceberg", object()))
    result = _use("--stdin", "--yes")
    assert "The iceberg table store cannot keep its catalogue in The Attic" in result.output
    assert "It works with the table store loft" in result.output


def test_each_service_of_an_installed_table_store_is_a_command(store: Store) -> None:
    helped = CliRunner().invoke(storage.storage_group, ["use", "--help"]).output
    assert "attic" in helped and "r2" in helped and "motherduck" not in helped
    assert "Ask in the attic." in _use("--help").output
    nowhere = CliRunner().invoke(storage.storage_group, ["use", "cellar"])
    assert nowhere.exit_code != 0 and "No such command" in nowhere.output
