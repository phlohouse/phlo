"""`phlo host` and `phlo deploy` for a project on a machine, with a folder in the machine's place.

The host of these tests runs each command here, in a folder that stands for the machine's disk.
So everything on the way there and back is real: the version that travels, the secrets, and
what the phlo on the machine answers. Only installing and `phlo deploy` there are stand-ins.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner, Result
from pyrage import x25519

from phlo.capabilities.hosts import HostChoice, HostError, HostPlan, HostState
from phlo.cli.commands import host
from phlo.cli.main import cli
from phlo.config.project import clear_config_cache, load_project_model
from phlo.hosting import machine

if TYPE_CHECKING:
    from collections.abc import Sequence

MACHINE_KEY = str(x25519.Identity.generate().to_public())
TELL_TIMES = host._tell_times
CONFIG = """\
format_version: 2
name: shop
env:
  PHLO_ORCHESTRATOR: dbos
infrastructure:
  container_backend: none
"""
# Writes down what it was asked, as the phlo of the machine would do it.
_NOTES = """\
#!{python}
import os, sys
with open({log!r}, "a") as log:
    print({name!r}, *sys.argv[1:], "by", os.environ.get("PHLO_ASKED_BY"), file=log)
if {name!r} == "phlo" and sys.argv[1:3] == ["secrets", "key"]:
    print({key!r})
"""


class LocalHost:
    """A host whose machine is a folder here."""

    title = "Test host"
    regions = (HostChoice("lhr", "London"), HostChoice("fra", "Frankfurt"))
    sizes = (HostChoice("small", "one processor"),)
    private_variables = ("TEST_TOKEN",)

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.now = "missing"
        self.did: list[str] = []
        self.wakes_at: datetime | None = None
        self.breaks = False
        self.others: set[str] = set()

    def check(self, plan: HostPlan) -> None:
        if plan.region not in {item.name for item in self.regions}:
            raise HostError(f"no region {plan.region}", hint="use lhr")

    def price(self, _plan: HostPlan) -> Sequence[str]:
        return ["It costs a penny."]

    def ready(self) -> None:
        self.did.append("ready")

    def create(self, _plan: HostPlan, _boot, _progress) -> None:
        if self.breaks:
            raise HostError("it broke half-way")
        self.now = "awake"
        self.did.append("create")

    def resize(self, plan: HostPlan, _progress) -> None:
        self.did.append(f"resize {plan.memory_mb}")

    def remove(self, _plan: HostPlan, _progress) -> None:
        self.now = "missing"

    def taken(self, plan: HostPlan) -> bool:
        return plan.name in self.others

    def state(self, _plan: HostPlan) -> HostState:
        return HostState(self.now, self.wakes_at)  # type: ignore[arg-type]  # reason: one of its states

    def wake(self, _plan: HostPlan) -> None:
        self.now = "awake"
        if (self.folder / "project" / machine.MARK).exists():  # Then the keeper starts there.
            (self.folder / "run").mkdir(exist_ok=True)
            (self.folder / "run" / "awake").touch()

    def command(self, _plan: HostPlan, command: str, *, terminal: bool) -> Sequence[str]:
        text = base64.b64decode(command.split()[-1]).decode()
        text = text.replace(machine.DATA, str(self.folder)).replace(
            machine.RUNNING, str(self.folder / "run")
        )
        project = self.folder / "project"
        return ["sh", "-c", f"cd {project} 2>/dev/null || cd {self.folder}\n{text}"]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    root, disk, programs = tmp_path / "shop", tmp_path / "disk", tmp_path / "bin"
    for folder in (root, disk, programs):
        folder.mkdir()
    log = tmp_path / "log"
    for name in ("uv", "phlo"):
        (programs / name).write_text(
            _NOTES.format(python=sys.executable, log=str(log), name=name, key=MACHINE_KEY)
        )
        (programs / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}:{Path(sys.executable).parent}:{os.environ['PATH']}")
    monkeypatch.setenv("PHLO_AUTH_SUBJECT", "ana")
    monkeypatch.delenv("PHLO_ORCHESTRATOR", raising=False)
    machine_here = LocalHost(disk)
    monkeypatch.setattr("phlo.hosting.settings.known_hosts", lambda: {"test": machine_here})
    monkeypatch.setattr("phlo.cli.commands.host._KNOWN_SECONDS", 0)
    monkeypatch.setattr("phlo.cli.commands.host._tell_times", lambda _project: None)
    monkeypatch.setattr("phlo.backup.schedule.remove", lambda _root: True)
    monkeypatch.chdir(root)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(root))
    clear_config_cache()

    def git(*arguments: str) -> str:
        who = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
        done = subprocess.run(
            ["git", *who, *arguments], cwd=root, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    (root / "phlo.yaml").write_text(CONFIG)
    (root / "uv.lock").write_text("version = 1\n")
    (root / ".gitignore").write_text(".phlo/\n")
    git("init", "--quiet", "--initial-branch=main")
    git("add", "--all")
    git("commit", "--quiet", "--message", "First")

    def commit(tag: str) -> None:
        git("add", "--all")
        git("commit", "--quiet", "--allow-empty", "--message", tag)
        git("tag", tag)

    return SimpleNamespace(
        root=root,
        there=disk / "project",
        host=machine_here,
        git=git,
        commit=commit,
        log=lambda: log.read_text().splitlines() if log.exists() else [],
    )


def phlo(*arguments: str) -> Result:
    clear_config_cache()
    return CliRunner().invoke(cli, list(arguments))


@pytest.fixture
def on_host(world: SimpleNamespace) -> SimpleNamespace:
    """The project with a machine, and its first version there."""
    assert phlo("host", "add", "test", "--name", "shop-1", "--yes").exit_code == 0
    (world.root / ".phlo" / "secrets").mkdir(parents=True, exist_ok=True)
    from phlo.config.project_secrets import update_project_secrets

    update_project_secrets(world.root / ".phlo", {"SHOP_API_KEY": "from-here"})
    world.commit("v1")
    result = phlo("deploy", "v1", "--yes")
    assert result.exit_code == 0, result.output
    world.first = result.output
    return world


# -- add and remove


def test_add_shows_the_price_and_makes_nothing_without_a_yes(world) -> None:
    refused = phlo("host", "add", "test")
    assert refused.exit_code != 0 and "It costs a penny." in refused.output
    assert "create" not in world.host.did
    assert load_project_model(world.root).host is None


def test_add_writes_the_machine_down_and_enables_what_runs_the_schedules(world) -> None:
    result = phlo("host", "add", "test", "--region", "fra", "--yes")
    assert result.exit_code == 0, result.output
    assert "This computer no longer makes the scheduled backups" in result.output
    clear_config_cache()
    config = load_project_model(world.root)
    assert config.host is not None
    assert config.host.region == "fra" and config.host.name.startswith("shop-")
    assert "dbos-worker" in (world.root / "phlo.yaml").read_text()
    again = phlo("host", "add", "test", "--yes")
    assert again.exit_code != 0 and "already exists" in again.output


def test_a_machine_made_half_way_is_finished_under_the_same_name(world) -> None:
    world.host.breaks = True
    assert "it broke half-way" in phlo("host", "add", "test", "--yes").output
    clear_config_cache()
    before = load_project_model(world.root).host
    world.host.breaks = False
    assert phlo("host", "add", "test", "--yes").exit_code == 0
    clear_config_cache()
    assert load_project_model(world.root).host == before is not None


def test_a_new_machine_never_takes_over_something_of_that_name(world) -> None:
    world.host.others = {"shop-1"}
    before = (world.root / "phlo.yaml").read_text()
    result = phlo("host", "add", "test", "--name", "shop-1", "--yes")
    assert result.exit_code != 0 and "Choose another name with --name" in result.output
    assert "create" not in world.host.did
    assert (world.root / "phlo.yaml").read_text() == before


@pytest.mark.parametrize(
    ("arguments", "said"),
    [
        (("mars",), "No installed package provides the host mars"),
        (("test", "--region", "mars"), "no region mars"),
    ],
)
def test_add_refuses_what_cannot_be(world, arguments, said) -> None:
    result = phlo("host", "add", *arguments, "--yes")
    assert result.exit_code != 0 and said in result.output


def test_a_project_in_containers_is_refused(world) -> None:
    (world.root / "phlo.yaml").write_text("format_version: 2\nname: shop\n")
    result = phlo("host", "add", "test", "--yes")
    assert result.exit_code != 0 and "run in containers" in result.output


def test_remove_wants_the_name(on_host) -> None:
    assert "not shop-2" in phlo("host", "remove", "--confirm", "shop-2").output
    assert on_host.host.now == "awake"
    result = phlo("host", "remove", "--confirm", "shop-1")
    assert result.exit_code == 0 and on_host.host.now == "missing"
    clear_config_cache()
    assert load_project_model(on_host.root).host is None


def test_resize_changes_the_machine_and_phlo_yaml(on_host) -> None:
    result = phlo("host", "resize", "--memory-mb", "4096", "--yes")
    assert result.exit_code == 0, result.output
    assert "resize 4096" in on_host.host.did
    clear_config_cache()
    config = load_project_model(on_host.root).host
    assert config is not None and config.memory_mb == 4096


# -- status


def test_status_says_when_it_wakes_and_does_not_wake_it(on_host) -> None:
    on_host.host.now = "asleep"
    on_host.host.wakes_at = datetime(2026, 2, 1, 6, 0, tzinfo=UTC)
    said = json.loads(phlo("host", "status", "--json").stdout)["data"]
    assert (said["state"], said["wakes_at"]) == ("asleep", "2026-02-01T06:00:00+00:00")
    assert "shop-1 is asleep, and wakes at" in phlo("host", "status").output
    assert on_host.host.now == "asleep"


# -- deploy


def test_the_first_deploy_copies_installs_and_starts_the_version(on_host) -> None:
    there = on_host.there
    head = subprocess.run(
        ["git", "describe", "--tags"], cwd=there, capture_output=True, text=True, check=True
    )
    assert head.stdout.strip() == "v1"
    assert (there / machine.MARK).is_file()
    assert "uv sync --frozen by None" in on_host.log()
    versions = json.loads((there / ".phlo" / "deploy" / "versions.json").read_text())
    assert versions["live"]["name"] == "v1" and versions["live"]["by"] == "ana"


def test_the_first_deploy_takes_the_secrets_along_without_showing_them(on_host) -> None:
    from phlo.config.project_secrets import read_project_secrets

    assert read_project_secrets(on_host.there / ".phlo")["SHOP_API_KEY"] == "from-here"
    assert "SHOP_API_KEY" in on_host.first and "from-here" not in on_host.first


def test_a_later_deploy_is_the_machines_own(on_host) -> None:
    on_host.commit("v2")
    result = phlo("deploy", "v2", "--yes")
    assert result.exit_code == 0, result.output
    assert "phlo deploy v2 --wait-minutes 60 --yes by ana" in on_host.log()
    known = subprocess.run(
        ["git", "tag"], cwd=on_host.there, capture_output=True, text=True, check=True
    )
    assert known.stdout.split() == ["v1", "v2"]
    phlo("deploy", "--back", "--yes")
    assert "phlo deploy --back --wait-minutes 60 --yes by ana" in on_host.log()
    phlo("deploy", "--status")
    assert "phlo deploy --status by ana" in on_host.log()


def test_json_and_a_dry_run_of_the_first_version(world) -> None:
    assert phlo("host", "add", "test", "--name", "shop-1", "--yes").exit_code == 0
    world.commit("v1")
    said = json.loads(phlo("deploy", "v1", "--dry-run", "--json").stdout)
    assert said["status"] == "planned" and said["data"]["first"] is True
    assert not world.there.exists()
    done = phlo("deploy", "v1", "--yes", "--json")
    assert json.loads(done.stdout)["status"] == "deployed", done.output


def test_the_machines_key_goes_only_into_the_version_that_is_asked_for(
    on_host, monkeypatch, tmp_path
) -> None:
    from phlo.config.layout import SHARED_LAYOUT_MARKER
    from phlo.config.project_secrets import (
        encrypt_project_secrets,
        project_recipients,
        update_project_secrets,
    )

    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(tmp_path / "keys.txt"))
    monkeypatch.delenv("SOPS_AGE_KEY", raising=False)
    phlo_dir = on_host.root / ".phlo"
    (phlo_dir / ".gitignore").write_text(SHARED_LAYOUT_MARKER + "\n*\n")
    update_project_secrets(phlo_dir, {"SHOP_API_KEY": "from-here"})
    where = encrypt_project_secrets(phlo_dir)
    on_host.git("add", "--force", str(where))
    on_host.commit("v2")
    before = where.read_bytes()
    looked = phlo("deploy", "v2", "--dry-run")
    assert looked.exit_code != 0 and "Without --dry-run" in looked.output
    assert where.read_bytes() == before

    on_host.commit("v3")
    older = phlo("deploy", "v2", "--yes")
    assert older.exit_code != 0 and "git checkout v2" in older.output
    assert where.read_bytes() == before

    asked = phlo("deploy", "v3", "--yes")
    assert asked.exit_code != 0 and "git commit" in asked.output
    assert MACHINE_KEY in project_recipients(phlo_dir)
    on_host.git("commit", "--quiet", "--message", "key", "--", str(where))
    result = phlo("deploy", "HEAD", "--yes")
    assert result.exit_code == 0, result.output


def test_deploy_asks_before_it_changes_the_machine(on_host) -> None:
    on_host.commit("v2")
    assert phlo("deploy", "v2").exit_code != 0
    assert not any("deploy v2" in line for line in on_host.log())


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda root: (root / "uv.lock").unlink(), "has no uv.lock"),
        (lambda root: (root / "phlo.yaml").write_text(CONFIG), "does not mention the machine"),
    ],
)
def test_a_version_that_cannot_run_there_is_not_sent(on_host, change, said) -> None:
    settings = (on_host.root / "phlo.yaml").read_text()
    change(on_host.root)
    on_host.commit("v2")
    (on_host.root / "phlo.yaml").write_text(settings)
    result = phlo("deploy", "v2", "--yes")
    assert result.exit_code != 0 and said in result.output


def test_on_the_machine_itself_deploy_changes_the_folder(on_host, monkeypatch) -> None:
    from phlo.cli.commands.host import hosted

    clear_config_cache()
    assert hosted(on_host.root) is not None
    assert hosted(on_host.there) is None


def test_it_tells_when_the_machine_wakes_and_what_is_not_taken_care_of(
    on_host, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = (on_host.there / "phlo.yaml").read_text()
    wakes = settings.replace("host:\n", 'host:\n  wake: ["0 */4 * * *"]\n')
    (on_host.there / "phlo.yaml").write_text(wakes)
    clear_config_cache()
    from phlo.config.project_secrets import update_project_secrets

    update_project_secrets(on_host.root / ".phlo", {"BUCKET_KEY": "b"})
    project = host.hosted(on_host.root)
    assert project is not None
    TELL_TIMES(project)
    said = capsys.readouterr().out
    assert "wakes for: 0 */4 * * * (UTC)" in said
    assert "No backup is sent off the machine yet" in said
    assert (
        "The machine does not have BUCKET_KEY. To copy what is missing: phlo host secrets" in said
    )


# -- secrets, commands and backups


def test_secrets_copies_what_is_missing_and_replaces_only_by_name(on_host) -> None:
    from phlo.config.project_secrets import read_project_secrets, update_project_secrets

    update_project_secrets(on_host.root / ".phlo", {"SHOP_API_KEY": "newer", "OTHER": "o"})
    result = phlo("host", "secrets", "--yes")
    assert result.exit_code == 0, result.output
    there = read_project_secrets(on_host.there / ".phlo")
    assert (there["OTHER"], there["SHOP_API_KEY"]) == ("o", "from-here")
    assert "phlo services restart by None" in on_host.log()
    assert phlo("host", "secrets", "SHOP_API_KEY", "--yes").exit_code == 0
    assert read_project_secrets(on_host.there / ".phlo")["SHOP_API_KEY"] == "newer"
    assert "every secret" in phlo("host", "secrets").output
    assert "no secret NOPE" in phlo("host", "secrets", "NOPE").output


def test_run_ends_as_the_command_does(on_host) -> None:
    assert phlo("host", "run", "--", "sh", "-c", "exit 7").exit_code == 7
    assert phlo("host", "run", "--", "phlo", "status", "--json").exit_code == 0
    assert "phlo status --json by ana" in on_host.log()


def test_commands_say_what_is_missing(world) -> None:
    assert "This project has no machine yet" in phlo("host", "run", "ls").output
    phlo("host", "add", "test", "--yes")
    assert "has no version of the project yet" in phlo("host", "run", "ls").output


def test_a_backup_schedule_is_only_written_down(on_host, monkeypatch) -> None:
    """The machine follows the setting. This computer's tables are not the live ones."""

    def install(*_arguments: object, **_options: object) -> None:
        raise AssertionError("installed here")

    monkeypatch.setattr("phlo.backup.schedule.install", install)
    result = phlo("backup", "schedule", "enable", "--cron", "0 3 * * *")
    assert result.exit_code == 0, result.output
    assert "the machine shop-1" in result.output and "phlo deploy HEAD" in result.output
    clear_config_cache()
    assert load_project_model(on_host.root).backup.schedule == "0 3 * * *"
    said = json.loads(phlo("backup", "schedule", "status", "--json").stdout)["data"]
    assert said["scheduler"] == "the machine shop-1" and "problem" not in said
    off = phlo("backup", "schedule", "disable")
    assert "Backup schedule removed" in off.output and "phlo deploy HEAD" in off.output
    monkeypatch.setattr("phlo.backup.schedule.remove", lambda _root: False)
    phlo("backup", "schedule", "enable", "--cron", "0 3 * * *")
    said = json.loads(phlo("backup", "schedule", "disable", "--json").stdout)["data"]
    assert said["removed"] is True
    assert "No backup schedule" in phlo("backup", "schedule", "disable").output


# -- sharing it


def test_share_is_about_the_machines_observatory(on_host) -> None:
    result = phlo("share", "on", "fake", "--admin", "ana@example.com", "--set", "a=b", "--yes")
    assert result.exit_code == 0, result.output
    assert on_host.log()[-1] == (
        "phlo share on fake --admin ana@example.com --https-port 443 --set a=b --yes by ana"
    )
    phlo("share", "status", "--json")
    assert on_host.log()[-1] == "phlo share status --json by ana"
    phlo("share", "off")
    assert on_host.log()[-1] == "phlo share off by ana"
    # What this folder shares itself is closed first.
    (on_host.root / ".phlo/sharing.json").write_text("{")
    closed = phlo("share", "off")
    assert "Run the command again" in closed.output, closed.output
    assert on_host.log()[-1] == "phlo share off by ana" and len(on_host.log()) == 4


def test_open_gives_the_shared_address(on_host, monkeypatch) -> None:
    from phlo.config.sharing import Sharing
    from phlo.hosting.client import HostedProject
    from phlo.sharing import keep

    monkeypatch.setattr(
        "phlo.cli.commands.services.containerless.process_services", lambda _root: ["observatory"]
    )
    ports = []

    async def carry(_self, port, opened) -> None:
        ports.append(port)
        opened(port)
        raise KeyboardInterrupt

    monkeypatch.setattr(HostedProject, "carry", carry)
    assert "http://localhost:3100" in phlo("host", "open", "--port", "3100").output
    keep(on_host.there, Sharing("fake", "shop-1.example.net", 443, "k" * 40))
    assert "https://shop-1.example.net" in phlo("host", "open").output
    assert ports == [3100, None]


def test_roles_given_on_the_machine_come_here_when_a_version_changes_them_too(on_host) -> None:
    here, there = (root / "access/roles.yaml" for root in (on_host.root, on_host.there))
    here.parent.mkdir()
    users = [f"user{number}: viewer" for number in range(9)]
    here.write_text("\n".join(users) + "\n")
    on_host.commit("v2")
    subprocess.run(["git", "fetch", "-q", on_host.root, "main"], cwd=on_host.there, check=True)
    subprocess.run(["git", "checkout", "-q", "FETCH_HEAD"], cwd=on_host.there, check=True)

    # Only the machine has changed them: they stay there.
    there.write_text("\n".join([*users, "zoe: viewer"]) + "\n")
    on_host.commit("v3")
    assert phlo("deploy", "v3", "--yes").exit_code == 0
    here.write_text("\n".join(["ana: admin", *users]) + "\n")
    on_host.commit("v4")
    mine = here.read_text()
    looked = phlo("deploy", "v4", "--dry-run")
    assert looked.exit_code != 0 and "Without --dry-run" in looked.output
    assert here.read_text() == mine
    asked = phlo("deploy", "v4", "--yes")
    assert asked.exit_code != 0 and "git add access/roles.yaml" in asked.output, asked.output
    assert here.read_text() == "\n".join(["ana: admin", *users, "zoe: viewer"]) + "\n"
    # Another version than the one here is not brought together with it, nor put live.
    older = phlo("deploy", "v2", "--yes")
    assert older.exit_code == 0, older.output  # It has the file as the machine's version does.
    here.write_text(mine)
    on_host.commit("v4b")
    here.write_text("# Later.\n" + mine)
    on_host.commit("v4c")
    before = here.read_text()
    older = phlo("deploy", "v4b", "--yes")
    assert older.exit_code != 0 and "git checkout v4b" in older.output, older.output
    assert "--replace-roles" in older.output and here.read_text() == before
    on_host.git("reset", "--quiet", "--hard", "v4")
    here.write_text("\n".join(["ana: admin", *users, "zoe: viewer"]) + "\n")
    # They have to be in the version, and then they go live.
    assert "git add access/roles.yaml" in phlo("deploy", "v4", "--yes").output
    # Somebody decided against one of them, which counts.
    here.write_text("\n".join(["ana: admin", *users]) + "\n# Not Zoe.\n")
    on_host.commit("v5")
    result = phlo("deploy", "v5", "--yes")
    assert result.exit_code == 0, result.output
    assert "phlo deploy v5 --wait-minutes 60 --replace-roles --yes by ana" in on_host.log()

    # The same line, changed on both sides, is marked.
    there.write_text("\n".join(["user0: editor", *users[1:]]) + "\n")
    here.write_text("\n".join(["user0: admin", *users[1:]]) + "\n")
    on_host.commit("v6")
    asked = phlo("deploy", "v6", "--yes")
    assert "marked with <<<<<<<" in asked.output and "<<<<<<<" in here.read_text()
