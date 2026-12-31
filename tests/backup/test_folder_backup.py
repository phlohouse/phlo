"""Backups of a project without containers: its files, while nothing writes to them."""

from __future__ import annotations

import gzip
import random
import subprocess
import tarfile
from collections.abc import Sequence
from pathlib import Path

import pytest

from phlo.backup import (
    create_backup,
    engine,
    project_files,
    restore_backup,
    settings_files,
    verify_backup,
)
from phlo.backup.engine import BackupError
from phlo.backup.schedule import run_job
from phlo.backup.stack import StackError
from phlo.cache_folders import mark_cache
from phlo.capabilities.interfaces import FilesHome
from phlo.deploy.hold import DeployUnderWay, starting_runs
from phlo.hosting.machine import MARK


class _Services:
    def __init__(self, project: Path) -> None:
        self.project = project
        self.up = ["api", "worker"]
        self.calls: list[str] = []
        self.refuse_start = False
        self.started_a_run: bool | None = None

    def containers(self) -> None:
        return None

    def running_services(self) -> list[str]:
        return list(self.up)

    def stop(self, services: Sequence[str]) -> None:
        self.calls.append(f"stop {' '.join(services)}")
        self.up = [name for name in self.up if name not in services]
        try:
            with starting_runs(self.project, "phlo run orders"):
                self.started_a_run = True
        except DeployUnderWay:
            self.started_a_run = False

    def start(self, services: Sequence[str]) -> None:
        self.calls.append(f"start {' '.join(services)}")
        if self.refuse_start:
            raise StackError("port 4000 is taken")
        self.up += services


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "shop"
    lake = root / ".phlo" / "lake" / "raw"
    lake.mkdir(parents=True)
    (lake / "orders.parquet").write_bytes(b"first")
    (root / "phlo.yaml").write_text(
        "name: shop\ninfrastructure:\n  container_backend: none\n", encoding="utf-8"
    )
    (root / ".phlo" / "runs.sqlite").write_bytes(b"history")
    (mark_cache(root / ".phlo" / "engine") / "program").write_bytes(b"x" * 100)
    (root / ".phlo" / "native-logs").mkdir()
    (root / ".phlo" / "native-logs" / "api.log").write_text("noise", encoding="utf-8")
    return root


def test_a_backup_is_the_folder_while_nothing_writes(project: Path) -> None:
    (project / ".phlo" / "sharing.json").write_text("{}")  # About this computer.
    services = _Services(project)

    result = create_backup(project, services=services)

    assert services.calls == ["stop api worker", "start api worker"]
    assert services.started_a_run is False
    assert verify_backup(result.path).ok
    with tarfile.open(result.path / "project" / "files.tar.gz") as tar:
        names = tar.getnames()
    assert ".phlo/lake/raw/orders.parquet" in names and ".phlo/runs.sqlite" in names
    assert not [name for name in names if "engine" in name or "native" in name or "sharing" in name]


def test_an_upgrade_finds_the_services_stopped_after_its_backup(project: Path) -> None:
    services = _Services(project)
    result = create_backup(project, services=services, restart=False)
    assert services.calls == ["stop api worker"]
    assert result.manifest["running_services"] == ["api", "worker"]


@pytest.mark.parametrize("restart", [True, False])
@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt])
@pytest.mark.parametrize("part", ["project_files.backup", "_manifest", "_finish_set"])
def test_a_backup_that_stops_half_way_leaves_nothing_and_starts_the_services(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    part: str,
    failure: type[BaseException],
    restart: bool,
) -> None:
    def full(*_args: object) -> None:
        raise failure

    monkeypatch.setattr(f"phlo.backup.engine.{part}", full)
    services = _Services(project)
    with pytest.raises(failure):
        create_backup(project, services=services, restart=restart)
    assert services.running_services() == ["api", "worker"]
    assert not list((project / ".phlo" / "backups").glob(".*.partial"))


def test_files_of_many_blocks_come_back_the_same(project: Path) -> None:
    lake = project / ".phlo" / "lake" / "raw"
    files = {"none": b"", "random": random.Random(1).randbytes(3_500_000), "even": b"ab" * 2**20}
    for name, content in files.items():
        (lake / name).write_bytes(content)
    services = _Services(project)
    backup = create_backup(project, services=services)
    with gzip.open(backup.path / "project" / "files.tar.gz") as packed:
        assert len(packed.read()) > 5_500_000  # The standard tools read all of it.
    for name in files:
        (lake / name).write_bytes(b"changed")

    restore_backup(project, backup.backup_id, confirm=backup.backup_id, services=services)

    assert {name: (lake / name).read_bytes() for name in files} == files


def test_table_files_in_a_bucket_are_named_as_missing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = FilesHome("s3://lake/shop/", "https://nas:9000", in_project=False)
    monkeypatch.setattr(engine, "files_home", lambda: home)
    said: list[str] = []
    result = create_backup(project, progress=said.append, services=_Services(project))
    assert result.manifest["object_store_outside_stack"] == "s3://lake/shop/"
    assert any("s3://lake/shop/" in line and "not in this backup" in line for line in said)


def test_a_catalogue_at_a_service_is_named_as_missing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    place = {"service": "ducks", "database": "shop", "place": "the Ducks database shop"}
    monkeypatch.setattr(engine, "catalogue_place", lambda: place)
    said: list[str] = []
    create_backup(project, progress=said.append, services=_Services(project))
    assert any("the Ducks database shop" in line and "not in this backup" in line for line in said)


def test_a_restore_brings_back_exactly_that_moment(project: Path) -> None:
    services = _Services(project)
    backup = create_backup(project, services=services)
    lake = project / ".phlo" / "lake" / "raw"
    (lake / "orders.parquet").write_bytes(b"changed")
    (lake / "later.parquet").write_bytes(b"later")
    (project / ".phlo" / "made-later").mkdir()
    (project / ".phlo" / "made-later" / "state").write_bytes(b"later")

    restored = restore_backup(
        project, backup.backup_id, confirm=backup.backup_id, services=services
    )

    assert (lake / "orders.parquet").read_bytes() == b"first"
    assert not (lake / "later.parquet").exists()
    assert not list((project / ".phlo" / "made-later").glob("*"))
    assert (project / ".phlo" / "engine" / "program").is_file()  # programs stay
    assert restored.restarted == ("api", "worker")


def test_a_backup_restores_into_a_fresh_copy_of_the_project(project: Path, tmp_path: Path) -> None:
    backup = create_backup(project, services=_Services(project))
    clone = tmp_path / "clone"
    (clone / ".phlo").mkdir(parents=True)
    (clone / "phlo.yaml").write_text((project / "phlo.yaml").read_text(), encoding="utf-8")
    services = _Services(clone)
    services.up = []

    restore_backup(clone, backup.path, confirm=backup.backup_id, services=services)

    assert (clone / ".phlo" / "lake" / "raw" / "orders.parquet").read_bytes() == b"first"
    assert services.calls == []


def test_a_hosted_project_keeps_the_settings_of_its_live_version(
    project: Path, tmp_path: Path
) -> None:
    backup = create_backup(project, services=_Services(project))
    machine = tmp_path / "machine"
    (machine / MARK).parent.mkdir(parents=True)
    (machine / MARK).touch()
    own = (project / "phlo.yaml").read_text().replace("name: shop", "name: shop-there")
    own += "include:\n  - config/later.yaml\n"
    (machine / "phlo.yaml").write_text(own)
    # A settings file that this version has and the backup does not know.
    (machine / "config").mkdir()
    (machine / "config" / "later.yaml").write_text("description: a shop\n")
    (machine / "orders.sql").write_text("select 1")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for command in (
        ["init", "-q"],
        ["add", "phlo.yaml", "config", "orders.sql"],
        ["commit", "-qm", "one"],
    ):
        subprocess.run([*git, *command], cwd=machine, check=True)
    (machine / "orders.sql").write_text("select 2")

    restore_backup(machine, backup.path, confirm=backup.backup_id, services=_Services(machine))

    assert (machine / ".phlo" / "lake" / "raw" / "orders.parquet").read_bytes() == b"first"
    assert (machine / "phlo.yaml").read_text() == own
    assert (machine / "config" / "later.yaml").read_text() == "description: a shop\n"
    # It is still the machine, and what no backup holds stays as somebody left it.
    assert (machine / MARK).is_file()
    assert (machine / "orders.sql").read_text() == "select 2"


def test_services_that_do_not_start_again_do_not_lose_the_backup(project: Path) -> None:
    services = _Services(project)
    services.refuse_start = True

    result = create_backup(project, services=services)

    assert verify_backup(result.path).ok
    assert "port 4000 is taken" in result.warnings[0]


def test_what_only_containers_have_is_refused(project: Path) -> None:
    services = _Services(project)
    with pytest.raises(BackupError, match="while it runs"):
        create_backup(project, services=services, online=True)
    with pytest.raises(StackError, match="without containers"):
        create_backup(project)
    backup = create_backup(project, services=services)
    with pytest.raises(BackupError, match="own kind"):
        restore_backup(project, backup.backup_id, confirm=backup.backup_id)


def test_the_nightly_backup_deletes_the_ones_that_are_too_old(project: Path) -> None:
    with (project / "phlo.yaml").open("a", encoding="utf-8") as settings:
        settings.write("backup: {retention: {keep_last: 1}}\n")
    first = run_job(project, services=_Services(project))
    second = run_job(project, services=_Services(project))

    assert second["status"] == "success"
    # Both may be made in the same second, and then either is the newest.
    [deleted] = second["prune"]["local"]["deleted"]
    [kept] = [path.name for path in (project / ".phlo" / "backups").glob("*Z-*")]
    assert {deleted, kept} == {first["backup_id"], second["backup_id"]}


def test_what_tools_keep_in_volumes_goes_along(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool in a container beside the processes has its data outside the project's folder."""
    tools = object()
    volume = {"notes": b"first"}

    class WithTools(_Services):
        def containers(self) -> object:
            return tools

    def back_up(stack: object, folder: Path, _progress: object) -> dict[str, object]:
        assert stack is tools
        folder.mkdir()
        (folder / "notes").write_bytes(volume["notes"])
        return {"files": []}

    def restore(stack: object, folder: Path, _part: object, _progress: object) -> dict[str, object]:
        assert stack is tools
        volume["notes"] = (folder / "notes").read_bytes()
        return {}

    monkeypatch.setattr(engine.volumes, "volumes_to_copy", lambda _stack: {"notes": "shop_notes"})
    monkeypatch.setattr(engine.volumes, "disk_usage", lambda _stack, names: len(names))
    monkeypatch.setattr(engine.volumes, "backup", back_up)
    monkeypatch.setattr(engine.volumes, "restore", restore)
    monkeypatch.setattr(engine.volumes, "reconcile", lambda _part, _restored: [])
    backup = create_backup(project, services=WithTools(project))
    volume["notes"] = b"changed"

    with pytest.raises(BackupError, match="the data of its tools"):
        restore_backup(
            project, backup.backup_id, confirm=backup.backup_id, services=_Services(project)
        )
    restore_backup(project, backup.backup_id, confirm=backup.backup_id, services=WithTools(project))
    assert volume["notes"] == b"first"


def test_the_lock_of_the_running_helper_stays_out(project: Path) -> None:
    """A restore that replaced it would let a second helper start beside the first."""
    jobs = project / ".phlo" / "host-jobs"
    jobs.mkdir()
    (jobs / "helper.lock").write_text("mine")
    backup = create_backup(project, services=_Services(project))
    (jobs / "helper.lock").write_text("still mine")
    restore_backup(project, backup.backup_id, confirm=backup.backup_id, services=_Services(project))
    assert (jobs / "helper.lock").read_text() == "still mine"


def _state(project: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(project)): path.read_bytes()
        for path in (project / ".phlo").rglob("*")
        if path.is_file() and "backups" not in path.parts and path.suffix != ".lock"
    }


def test_a_link_that_could_not_come_back_is_refused_when_the_backup_is_made(
    project: Path, tmp_path: Path
) -> None:
    (project / ".phlo" / "lake" / "raw" / "near").symlink_to("orders.parquet")
    services = _Services(project)
    backup = create_backup(project, services=services)
    restore_backup(project, backup.backup_id, confirm=backup.backup_id, services=services)
    assert (project / ".phlo" / "lake" / "raw" / "near").read_bytes() == b"first"

    (project / ".phlo" / "lake" / "shared").symlink_to(tmp_path)
    with pytest.raises(BackupError, match=r"\.phlo/lake/shared could not be restored"):
        create_backup(project, services=services)
    assert services.running_services() == ["api", "worker"]


@pytest.mark.parametrize("trouble", ["link", "unlisted", "cut", "space"])
def test_a_restore_that_cannot_finish_changes_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch, trouble: str
) -> None:
    services = _Services(project)
    backup = create_backup(project, services=services)
    archive = backup.path / "project" / "files.tar.gz"
    if trouble in {"link", "unlisted"}:
        member = tarfile.TarInfo(".phlo/lake/far" if trouble == "link" else "README.md")
        if trouble == "link":
            member.type, member.linkname = tarfile.SYMTYPE, "/srv/shared"
        with tarfile.open(archive, "w:gz") as tar:
            tar.addfile(member)
    elif trouble == "cut":
        archive.write_bytes(archive.read_bytes()[:-20])
    else:
        usage = project_files.shutil.disk_usage(project)
        monkeypatch.setattr(
            project_files.shutil, "disk_usage", lambda _path: usage._replace(free=10)
        )
    monkeypatch.setattr(
        engine,
        "verify_backup",
        lambda path: engine.VerifyResult(path.name, path, True, (), backup.manifest),
    )
    (project / ".phlo" / "lake" / "raw" / "today.parquet").write_bytes(b"today")
    before = _state(project)
    services.calls.clear()

    with pytest.raises(BackupError, match="Nothing was changed"):
        restore_backup(project, backup.backup_id, confirm=backup.backup_id, services=services)

    assert services.calls == []
    assert _state(project) == before


def test_a_restore_that_fails_halfway_puts_back_what_was_there(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = _Services(project)
    backup = create_backup(project, services=services)
    (project / ".phlo" / "lake" / "raw" / "orders.parquet").write_bytes(b"changed")
    (project / ".phlo" / "lake" / "raw" / "today.parquet").write_bytes(b"today")
    before = _state(project)
    move, moved = project_files.shutil.move, []

    def full(source: Path, target: Path) -> None:
        moved.append(target)
        if len(moved) == 2:
            raise OSError(28, "No space left on device")
        move(source, target)

    monkeypatch.setattr(project_files.shutil, "move", full)
    with pytest.raises(BackupError, match="as they were before"):
        restore_backup(project, backup.backup_id, confirm=backup.backup_id, services=services)

    assert len(moved) == 2
    assert _state(project) == before


def test_a_folder_that_others_use_keeps_its_permissions(project: Path, tmp_path: Path) -> None:
    shared = tmp_path / "nas"
    shared.mkdir()
    shared.chmod(0o777)
    result = create_backup(project, target=shared, services=_Services(project))
    assert shared.stat().st_mode & 0o777 == 0o777
    assert result.path.stat().st_mode & 0o777 == 0o700

    fresh = create_backup(project, target=tmp_path / "new", services=_Services(project))
    assert fresh.path.parent.stat().st_mode & 0o777 == 0o700


def test_backups_do_not_go_where_the_next_one_would_copy_them(project: Path) -> None:
    with pytest.raises(BackupError, match="part of what a backup copies"):
        create_backup(project, target=project / ".phlo" / "mine", services=_Services(project))


def test_a_linked_state_folder_is_an_error_that_says_what_to_do(
    project: Path, tmp_path: Path
) -> None:
    (project / ".phlo" / "lake").rename(tmp_path / "bigger-disk")
    (project / ".phlo" / "lake").symlink_to(tmp_path / "bigger-disk")
    with pytest.raises(BackupError, match=r"symlinked project path \.phlo/lake"):
        create_backup(project, services=_Services(project))


def test_a_restore_brings_back_the_settings_and_who_may_do_what(project: Path) -> None:
    services = _Services(project)
    main, roles = project / "phlo.yaml", project / "access" / "roles.yaml"
    main.write_text(main.read_text() + "include:\n  - settings/*.yaml\n")
    (project / "settings").mkdir()
    (project / "settings" / "alerts.yaml").write_text("alerts: {}\n")
    roles.parent.mkdir()
    roles.write_text("ana: viewer\n")
    then = main.read_text()
    backup = create_backup(project, services=services)
    [listed] = engine.list_backups(project)
    assert listed["has_settings"] is True

    main.write_text(then + "timezone: Europe/London\n")
    roles.write_text("{}\n")
    (project / "access" / "tables").mkdir()
    (project / "access" / "tables" / "orders.yaml").write_text("access_policies: {}\n")
    (project / "settings" / "later.yaml").write_text("api: {}\n")
    (project / "domains").mkdir()

    restore_backup(project, backup.path, confirm=backup.path.name, services=services)

    assert (main.read_text(), roles.read_text()) == (then, "ana: viewer\n")
    assert not (project / "access" / "tables").exists()
    # Both would count again, because the settings include the whole folder.
    assert [path.name for path in (project / "settings").iterdir()] == ["alerts.yaml"]
    assert (project / "domains").is_dir()


def test_a_backup_without_settings_leaves_those_of_now_alone(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = _Services(project)
    with monkeypatch.context() as before_settings_were_in_it:
        before_settings_were_in_it.setattr(settings_files, "paths", lambda _project: [])
        backup = create_backup(project, services=services)
    [listed] = engine.list_backups(project)
    assert listed["has_settings"] is False
    text = (project / "phlo.yaml").read_text() + "timezone: Europe/London\n"
    (project / "phlo.yaml").write_text(text)

    restore_backup(project, backup.path, confirm=backup.path.name, services=services)

    assert (project / "phlo.yaml").read_text() == text
