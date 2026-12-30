"""One table out of a backup: the copy that is opened, what it may touch, and its end."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo.backup import create_backup, tables
from phlo.backup.errors import BackupError
from phlo.backup.table_copy import FOLDER, ProjectCopy, StackCopy, copy_config, needed_services
from phlo.backup.table_copy_processes import FolderCopy

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def _said(answer: dict[str, Any], code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, f"starting up\n{json.dumps(answer)}\n", "")


class _Copy:
    """A copy that has one table, and remembers what was done with it."""

    def __init__(self, project: Path, missing: Sequence[str] = ()) -> None:
        self.root = project / FOLDER
        self.missing = list(missing)
        self.did: list[str] = []

    def open(self, set_dir: Path, parts: dict[str, Any], progress: Any) -> None:
        self.did.append("open")

    def run(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.did.append(" ".join(command[2:]))
        return _said({"tables": ["raw.orders"], "missing": self.missing})

    def close(self) -> None:
        self.did.append("close")


class _Project:
    """The project's side: it takes tables, unless it says why not."""

    def __init__(self, problem: str | None = None) -> None:
        self.problem = problem
        self.did: list[str] = []

    def __call__(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.did.append(" ".join(command[2:]))
        if self.problem:
            return _said({"problem": self.problem})
        done = {"table_name": "raw.orders", "state": "copied", "target_rows": 2}
        return _said({"tables": [done], "rows": {}})


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "shop"
    (root / ".phlo" / "lake").mkdir(parents=True)
    (root / ".phlo" / "lake" / "orders.parquet").write_bytes(b"then")
    (root / "phlo.yaml").write_text(
        "name: shop\ninfrastructure:\n  container_backend: none\n", encoding="utf-8"
    )
    (root / "domains").mkdir()
    (root / "domains" / "orders.py").write_text("code = 1\n", encoding="utf-8")
    return root


def _backup(project: Path, names: list[str] | None) -> Path:
    services: Any = SimpleNamespace(
        containers=lambda: None,
        running_services=list,
        stop=lambda _names: None,
        start=lambda _names: None,
    )
    return create_backup(project, services=services, tables=lambda: names).path


def _restore(project: Path, made: Path, copy: _Copy, run: _Project, **more: Any) -> Any:
    return tables.restore_tables(
        project,
        made,
        ["raw.orders"],
        copy,
        run,
        **{"containers": False, "progress": lambda _message: None, **more},
    )


def test_the_table_leaves_the_backup_before_the_project_takes_it(project: Path) -> None:
    copy, run = _Copy(project), _Project()

    result = _restore(project, _backup(project, ["raw.orders"]), copy, run, as_name="raw.then")

    assert copy.did == ["close", "open", "table-export --table raw.orders", "close"]
    assert run.did == ["table-check --table raw.orders --as raw.then", "table-import --as raw.then"]
    assert result.tables[0]["target_rows"] == 2 and not result.failed


def test_nothing_is_opened_for_a_table_that_cannot_come_back(project: Path) -> None:
    copy = _Copy(project)
    with pytest.raises(BackupError, match="has no table raw.orders"):
        _restore(project, _backup(project, ["raw.other"]), copy, _Project())
    with pytest.raises(BackupError, match="is there already"):
        _restore(project, _backup(project, None), copy, _Project("it is there already"))
    with pytest.raises(BackupError, match="runs without containers"):
        _restore(project, _backup(project, None), copy, _Project(), containers=True)
    assert copy.did == []


def test_the_copy_goes_when_the_table_turns_out_not_to_be_in_it(project: Path) -> None:
    copy, run = _Copy(project, missing=["raw.orders"]), _Project()
    with pytest.raises(BackupError, match="has no table raw.orders"):
        _restore(project, _backup(project, None), copy, run)
    assert copy.did[-1] == "close"
    assert not any("import" in command for command in run.did)


def test_a_backup_is_only_opened_to_look_when_it_has_no_list(project: Path) -> None:
    def names(made: Path, copy: _Copy) -> list[str]:
        quiet = {"containers": False, "progress": lambda _message: None}
        return tables.list_tables(project, made, lambda: copy, **quiet)

    copy = _Copy(project)
    assert names(_backup(project, []), copy) == [] and copy.did == []
    assert names(_backup(project, None), copy) == ["raw.orders"]
    assert copy.did == ["close", "open", "table-export", "close"]


def test_what_a_command_could_not_do_is_said() -> None:
    failed = subprocess.CompletedProcess([], 1, "", "service dagster is not running")
    with pytest.raises(BackupError, match="could not write the tables:\nservice dagster"):
        tables.answer(failed, "write the tables")


COMPOSE: dict[str, Any] = {
    "services": {
        "postgres": {"image": "postgres:18", "depends_on": ["setup"], "ports": ["5432:5432"]},
        "setup": {"image": "alpine"},
        "store": {
            "image": "store:1",
            "container_name": "shop-store",
            "restart": "always",
            "labels": {"phlo.backup.tables": "true"},
            "networks": {"lake": {"aliases": ["s3.shop"]}},
            "environment": {"PASSWORD": "${STORE_PASSWORD}"},
            "ports": ["9000:9000"],
            "volumes": ["store-data:/data"],
        },
        "spare": {"labels": ["phlo.backup.tables=true"], "profiles": ["extra"]},
        "older": {"image": "older:1"},
        "pages": {"image": "pages:1", "depends_on": {"store": None}},
        "worker": {"build": ".", "depends_on": {"pages": None}, "volumes": ["../:/app"]},
    },
    "volumes": {"store-data": {"name": "shared-store", "external": True}, "other": {}},
    "networks": {"lake": {"name": "company", "external": True}},
}


def test_only_what_holds_tables_starts_with_what_it_needs() -> None:
    assert needed_services(COMPOSE, running=()) == ["postgres", "setup", "store"]
    assert "spare" in needed_services(COMPOSE, running=["spare"])
    assert "older" in needed_services(COMPOSE, running=(), known=["older"])


def test_the_copy_has_nothing_that_leads_to_what_is_in_use(project: Path) -> None:
    (project / "lake.egg-info").mkdir()
    resolved: dict[str, Any] = {"services": {name: {} for name in COMPOSE["services"]}}
    volume = {"type": "volume", "source": "store-data", "target": "/data"}
    resolved["services"]["store"] = {"volumes": [volume]}
    code = {"type": "bind", "source": str(project), "target": "/app"}
    resolved["services"]["worker"] = {"volumes": [code]}
    held = {"paths": [{"path": ".phlo/lake"}, {"path": "phlo.yaml"}]}

    made = copy_config(
        COMPOSE,
        resolved,
        name="shop-table-restore",
        keep=["postgres", "setup", "store"],
        reader="worker",
        images={"postgres": "p", "setup": "a", "store": "s", "worker": "shop-worker"},
        project=ProjectCopy(project, held),
    )

    store = made["services"]["store"]
    assert not {"ports", "container_name", "restart", "labels"} & set(store)
    assert store["networks"] == {"default": {"aliases": ["s3.shop"]}}
    assert store["environment"] == {"PASSWORD": "${STORE_PASSWORD}"}  # and not its value
    assert (made["volumes"], made["networks"]) == ({"store-data": {}}, {"default": {}})
    assert made["services"]["postgres"]["depends_on"] == {"setup": {"condition": "service_started"}}
    worker = made["services"]["worker"]
    assert (worker["image"], "depends_on" in worker, "build" in worker) == (
        "shop-worker",
        False,
        False,
    )
    seen = {mount["target"]: mount for mount in worker["volumes"]}
    assert seen["/app"]["source"] == str(project / FOLDER)
    assert seen["/app/domains"] == {
        "type": "bind",
        "source": str(project / "domains"),
        "target": "/app/domains",
        "read_only": True,
    }
    # The backup says what these are, and a tool writes the last again.
    assert not {"/app/phlo.yaml", "/app/.phlo/lake", "/app/lake.egg-info"} & set(seen)


def test_a_service_from_after_the_backup_is_left_out(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def service(*sources: str) -> Any:
        return SimpleNamespace(
            mounts=[SimpleNamespace(type="volume", source=name) for name in sources]
        )

    model = SimpleNamespace(services={"store": service("a"), "newer": service("a", "b")})
    live: Any = SimpleNamespace(project_name="shop", project_dir=project, model=lambda: model)
    monkeypatch.setattr("phlo.backup.volumes.volumes_to_copy", lambda _stack: {"a", "b"})
    said: list[str] = []

    keep, held = StackCopy(live, "worker")._with_data(
        ["newer", "store"], {"volumes": {"a": {"file": "a.tar.gz"}, "c": {}}}, said.append
    )

    assert (keep, held["volumes"]) == (["store"], {"a": {"file": "a.tar.gz"}})
    assert said == ["Leaving out newer: the backup is from before it was there"]


def test_a_folder_is_opened_by_the_settings_of_then(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = _backup(project, None)
    settings = project / "phlo.yaml"
    settings.write_text(settings.read_text() + "services: {store: {enabled: true}}\n")
    (project / ".phlo" / "lake" / "orders.parquet").write_bytes(b"now")
    service = SimpleNamespace(name="store", dev={}, compose={"ports": ["${STORE_PORT:-1}:1"]})
    monkeypatch.setattr("phlo.backup.table_copy_processes.services_with_tables", lambda: [service])
    asked: list[Path] = []

    def enabled(root: Path) -> list[str]:
        asked.append(root)
        return ["store"] if "store" in (root / "phlo.yaml").read_text() else []

    copy = FolderCopy(project, enabled)
    copy.open(made, tables.read_set(project, made, containers=False)["parts"], lambda _said: None)

    assert asked == [project / FOLDER] and copy._services == []
    assert copy._environment["PHLO_PROJECT_PATH"] == str(project / FOLDER)
    assert int(copy._environment["STORE_PORT"]) > 1
    assert (copy.root / ".phlo" / "lake" / "orders.parquet").read_bytes() == b"then"
    assert (copy.root / "domains" / "orders.py").read_text() == "code = 1\n"
    copy.close()
    assert not copy.root.exists() and (project / "domains" / "orders.py").exists()


def test_a_store_in_a_container_beside_processes_opens_on_its_volumes_of_then(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parts = tables.read_set(project, _backup(project, None), containers=False)["parts"]
    parts["volumes"] = {"volumes": {"store-data": {"file": "s"}, "notes": {"file": "n"}}}
    did: list[Any] = []

    class Stack:
        project_name = "lakehouse-table-restore"
        phlo_dir = project / FOLDER / ".phlo"

        def __init__(self, root: Path, **options: Any) -> None:
            did.append((root, options["name"], options["settings"]["STORE_PORT"]))

        def config(self, *, interpolate: bool) -> dict[str, Any]:
            assert not interpolate
            store = {
                "container_name": "my-store",
                "depends_on": {"way": {"condition": "service_started"}},
                "image": "store:1",
                "networks": {"office": {"aliases": ["db"]}},
                "ports": ["9001:1", "9002:2"],
                "volumes": [
                    {"type": "bind", "source": str(project / "domains"), "target": "/code"},
                    {"type": "volume", "source": "store-data", "target": "/data"},
                ],
            }
            return {
                "services": {"notebooks": {}, "store": store, "way": {"image": "way:1"}},
                "volumes": {"store-data": {"name": "lakehouse_store-data"}},
                "networks": {"office": {"external": True}},
            }

        def model(self) -> Any:
            mounts = [SimpleNamespace(source="store-data")]
            named = {"store-data": f"{self.project_name}_store-data"}
            return SimpleNamespace(
                services={"store": SimpleNamespace(mounts=mounts)}, volumes=named
            )

        def up(self, services: list[str]) -> None:
            did.append(services)

    def filled(_stack: Any, _source: Path, held: dict[str, Any], _say: Any) -> dict[str, Any]:
        did.append(sorted(held["volumes"]))
        return held

    here = "phlo.backup.table_copy_processes"
    service = SimpleNamespace(name="store", dev={}, compose={"ports": ["${STORE_PORT:-1}:1"]})
    monkeypatch.setattr(f"{here}.services_with_tables", lambda: [service])
    monkeypatch.setattr(f"{here}.beside_processes.names", lambda _root: ["notebooks", "store"])
    monkeypatch.setattr(f"{here}.project_name", lambda _root: "lakehouse")
    monkeypatch.setattr(f"{here}.ComposeStack", Stack)
    monkeypatch.setattr(f"{here}.require_engine_space", lambda *_args: None)
    monkeypatch.setattr(f"{here}.volumes.restore", filled)
    monkeypatch.setattr(f"{here}.take_down", lambda _stack: did.append("down"))
    monkeypatch.setattr(f"{here}.remove_from_engine", lambda _stack, name: did.append(name))

    copy = FolderCopy(project, lambda _root: [])
    made = next((project / ".phlo" / "backups").glob("2*"))
    (made / "volumes").mkdir()
    (made / "volumes" / "s").write_bytes(b"rows")
    copy.open(made, parts, lambda _said: None)
    written = json.loads((copy.root / ".phlo" / "docker-compose.yml").read_text())
    copy.close()

    opened = (project / FOLDER, "lakehouse-table-restore", copy._environment["STORE_PORT"])
    # Nothing of the running one: its name, network, volumes, ports, and the way to its code.
    store = written["services"]["store"]
    assert sorted(written["services"]) == ["store", "way"] and "container_name" not in store
    assert store["networks"] == {"default": {"aliases": ["db"]}}
    assert written["networks"] == {"default": {}} and written["volumes"] == {"store-data": {}}
    assert store["ports"][0] == f"127.0.0.1:{copy._environment['STORE_PORT']}:1/tcp"
    assert store["ports"][1].endswith(":2/tcp") and "9002" not in store["ports"][1]
    assert store["volumes"][0]["source"] == str(copy.root / "domains")
    assert store["volumes"][1]["read_only"] is True
    assert did == [
        opened,
        opened,
        ["store-data"],
        ["store"],
        opened,
        "down",
        "lakehouse-table-restore",
    ]
