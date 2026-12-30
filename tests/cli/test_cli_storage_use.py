"""`phlo storage use` moves the tables' files in an order that a failure cannot spoil."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from click.testing import CliRunner, Result

from phlo.capabilities.interfaces import (
    BucketAddress,
    CopiedFiles,
    FilesHome,
    FilesMoveError,
)
from phlo.cli.commands import storage, storage_use
from phlo.cli.commands.services import setting_change
from phlo.cli.commands.services.utils import plan_stack, write_stack
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.config.project_secrets import read_project_secrets, update_project_secrets
from phlo.plugins.discovery import ServiceDefinition
from tests.support import FakeDiscovery

if TYPE_CHECKING:
    from collections.abc import Callable

R2 = "https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com"
KEYS = "the-id\nthe-key\n"
TO_R2 = ("r2", "--address", f"{R2}/lake", "--folder", "shop", "--stdin")
SERVICES = {
    "worker": ServiceDefinition(
        name="worker",
        description="w",
        image="w:1",
        phlo_dev=True,
        secret_env={"user": "999:999"},
        compose={"command": ["work"], "entrypoint": ["sh"]},
    ),
    "postgres": ServiceDefinition(name="postgres", description="p", image="p:1"),
}


class Stack:
    """The project's containers, which write down what is asked of them."""

    def __init__(self, happened: list[str]) -> None:
        self.happened = happened
        self.up = set(SERVICES)
        self.sick = False

    def running(self) -> list[str]:
        return sorted(self.up)

    def stop(self, names: list[str]) -> None:
        if names:
            self.happened.append(f"stop {' '.join(names)}")
            self.up -= set(names)

    def start(self, names: list[str]) -> None:
        if names:
            self.happened.append(f"start {' '.join(names)}")
            self.up |= set(names)

    def recreate(self, names: list[str]) -> None:
        self.happened.append(f"recreate {' '.join(names)}")
        self.up |= set(names)

    def running_services(self) -> list[str]:
        return list(SERVICES)

    def wait_healthy(self, names: list[str], _seconds: float) -> list[str]:
        started = [line for line in self.happened if line.startswith("recreate")]
        return names if self.sick and len(started) == 1 else []

    def last_words(self, _name: str) -> list[str]:
        return ["no such bucket"]


class Store:
    """A table store whose files can be anywhere."""

    def __init__(self, happened: list[str]) -> None:
        self.happened = happened
        self.fails: dict[str, Exception] = {}
        self.asked: BucketAddress | None = None

    def _do(self, what: str) -> None:
        self.happened.append(what)
        if what in self.fails:
            raise self.fails[what]

    def files_home(self) -> FilesHome:
        return FilesHome(str(Path.cwd() / ".phlo/lake"), in_project=True)

    def plan_files_move(self, bucket: BucketAddress | None) -> Store:
        self.asked = bucket
        self.source = self.files_home()
        self.target = FilesHome(bucket.url, bucket.endpoint, False) if bucket else self.source
        self.settings = {"LAKE_PATH": bucket.url if bucket else None, "LAKE_STYLE": None}
        self.secrets = {"LAKE_KEY": bucket.secret_key if bucket else None}
        return self

    def check(self) -> None:
        self._do("check")

    def copy(self, *, progress: Callable[[str], None]) -> CopiedFiles:
        self._do("copy")
        return CopiedFiles(2, 1500, 0)

    def try_tables(self) -> int:
        self._do("read")
        return 7

    def finish(self) -> None:
        self._do("finish")


@pytest.fixture
def happened() -> list[str]:
    return []


@pytest.fixture
def stack(happened: list[str]) -> Stack:
    return Stack(happened)


@pytest.fixture
def store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, happened: list[str], stack: Stack
) -> Store:
    found = Store(happened)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / ".gitignore").write_text(SHARED_LAYOUT_MARKER)
    config = {"name": "shop", "env": {"LAKE_STYLE": "path", "OTHER": 1}}
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump(config))

    class Discovery(FakeDiscovery):
        def __init__(self) -> None:
            super().__init__(SERVICES, default_names=tuple(SERVICES))

    write_stack(plan_stack(Discovery(), config, tmp_path / ".phlo"), config, tmp_path / ".phlo")
    monkeypatch.setattr(setting_change, "ServiceDiscovery", Discovery)
    monkeypatch.setattr("phlo.plugins.discovery.services.ServiceDiscovery", Discovery)
    monkeypatch.setattr(setting_change, "_containers", lambda _root: stack)
    monkeypatch.setattr(storage_use, "_Containers", lambda _root: stack)
    monkeypatch.setattr(storage_use, "movable_store", lambda: found)
    for name in ("LAKE_PATH", "LAKE_STYLE", "LAKE_KEY"):
        monkeypatch.delenv(name, raising=False)
    return found


def _use(*words: str, typed: str = KEYS) -> Result:
    return CliRunner().invoke(storage.storage_group, ["use", *words], input=typed)


def _settings() -> dict[str, Any]:
    return yaml.safe_load(Path("phlo.yaml").read_text())["env"]


def _secrets() -> dict[str, str]:
    return read_project_secrets(Path.cwd() / ".phlo")


def test_what_writes_tables_stops_only_for_the_last_part(store: Store, happened: list[str]) -> None:
    result = _use(*TO_R2, "--yes", "--json")
    assert result.exit_code == 0, result.output
    assert happened == [
        "check",
        "copy",
        "stop worker",
        "copy",
        "read",
        "recreate worker",
        "finish",
    ]
    assert store.asked == BucketAddress("s3://lake/shop/", "auto", R2, "the-id", "the-key")
    assert _settings() == {"OTHER": 1, "LAKE_PATH": "s3://lake/shop/"}
    assert _secrets() == {"LAKE_KEY": "the-key"}
    data = json.loads(result.stdout)["data"]
    assert (data["from"], data["to"]) == (".phlo/lake/", f"s3://lake/shop/ at {R2}")
    assert (data["moved"], data["tables"], data["files"], data["bytes"]) == (True, 7, 4, 3000)
    assert "the-key" not in result.output


def test_a_check_moves_nothing(store: Store, happened: list[str]) -> None:
    result = _use(*TO_R2, "--check")
    assert (result.exit_code, happened) == (0, ["check"])
    assert "works. Nothing was moved." in result.output


@pytest.mark.parametrize("step", ["check", "copy", "read"])
def test_a_move_that_fails_leaves_the_project_as_it_was(
    store: Store, stack: Stack, step: str
) -> None:
    store.fails[step] = FilesMoveError("The bucket is full")
    before = Path("phlo.yaml").read_text()
    result = _use(*TO_R2, "--yes")
    assert result.exit_code == 1
    assert "The bucket is full" in result.output and "Nothing changed" in result.output
    assert Path("phlo.yaml").read_text() == before and _secrets() == {}
    assert stack.up == set(SERVICES)


def test_a_service_that_fails_with_the_bucket_gets_the_old_place_back(
    store: Store, stack: Stack, happened: list[str]
) -> None:
    stack.sick = True
    before = Path("phlo.yaml").read_text()
    result = _use(*TO_R2, "--yes")
    assert result.exit_code == 1 and "The settings are as they were before" in result.output
    assert Path("phlo.yaml").read_text() == before and _secrets() == {}
    assert stack.up == set(SERVICES) and "finish" not in happened


def test_a_note_that_cannot_be_made_does_not_undo_a_move(store: Store) -> None:
    store.fails["finish"] = OSError("locked")
    assert _use(*TO_R2, "--yes").exit_code == 0
    assert _settings()["LAKE_PATH"] == "s3://lake/shop/"


def test_going_back_takes_the_settings_and_secrets_out(store: Store) -> None:
    _use(*TO_R2, "--yes")
    assert _use("here", "--yes").exit_code == 0
    assert (_settings(), _secrets()) == ({"OTHER": 1}, {})


def test_a_value_that_would_win_over_the_new_one_stops_the_move(
    store: Store, happened: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LAKE_KEY", "another")
    result = _use(*TO_R2, "--yes")
    assert result.exit_code == 1 and "LAKE_KEY is set in this terminal" in result.output
    assert happened == [] and "another" not in result.output


def test_a_file_that_would_win_puts_the_old_settings_back(store: Store) -> None:
    update_project_secrets(Path.cwd() / ".phlo", {"LAKE_PATH": "elsewhere"})
    result = _use(*TO_R2, "--yes")
    assert result.exit_code == 1 and "LAKE_PATH has another value" in result.output
    assert _settings() == {"LAKE_STYLE": "path", "OTHER": 1}
    assert _secrets() == {"LAKE_PATH": "elsewhere"}


@pytest.mark.parametrize(
    ("words", "typed", "said"),
    [
        (("r2", "--address", "https://example.com/lake", "--stdin"), KEYS, "address of an R2"),
        (TO_R2, "the-id\n", "--stdin needs the access key and the secret key"),
        (TO_R2, KEYS, "--yes"),
        (("s3", "--address", "s3://lake"), "", "--region"),
        (
            ("s3", "--address", "s3://lake", "--region", "x", "--endpoint", "http://localhost:9"),
            KEYS,
            "the project's containers cannot reach http://localhost:9",
        ),
    ],
)
def test_what_is_missing_or_wrong_is_said_before_anything_moves(
    store: Store, happened: list[str], words: tuple[str, ...], typed: str, said: str
) -> None:
    result = _use(*words, typed=typed)
    assert result.exit_code != 0 and said in result.output
    assert "copy" not in happened


def test_a_store_that_cannot_move_says_what_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    monkeypatch.setattr(
        "phlo.capabilities.resolver.resolve_capability",
        lambda _kind: SimpleNamespace(name="shelf", provider=object()),
    )
    result = _use("here", "--yes")
    assert result.exit_code == 1
    assert "the shelf table store cannot move its files" in result.output
