"""`phlo secrets rotate`: plan from service declarations, apply, restart, verify, undo."""

from __future__ import annotations

import base64
import sys
import types
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from phlo import secret_rotation as rotation
from phlo.config import project_secrets as store
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.config.secret_ages import secret_ages, set_secret_ages
from phlo.plugins.discovery._service_definition import SecretRotation, ServiceDefinition
from phlo.upgrade.engine import CommandResult

if TYPE_CHECKING:
    from pathlib import Path

PREVIOUS = store.ROTATION_PREVIOUS_PREFIX


@pytest.fixture
def key_file(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "home" / "keys.txt"
    monkeypatch.setenv("SOPS_AGE_KEY_FILE", str(path))
    monkeypatch.delenv("SOPS_AGE_KEY", raising=False)
    return path


@pytest.fixture
def root(tmp_path) -> Path:
    root = tmp_path / "project"
    phlo_dir = root / ".phlo"
    (phlo_dir / "secrets").mkdir(parents=True)
    (phlo_dir / "overrides").mkdir()
    (phlo_dir / ".gitignore").write_text(SHARED_LAYOUT_MARKER + "\n*\n")
    return root


class Calls(list):
    module: types.ModuleType


@pytest.fixture
def calls(monkeypatch) -> Calls:
    """A provider module whose apply/verify functions record what they were given."""
    recorded = Calls()
    module = types.ModuleType("fake_rotation")
    module.fail = set()

    def make(kind):
        def function(context):
            recorded.append((kind, context.name, context.old, context.new, context.service))
            failing = module.fail
            if (kind, context.name, context.new) in failing or (kind, context.name) in failing:
                raise RuntimeError(f"{kind} {context.name} broke")

        return function

    module.apply = make("apply")
    module.verify = make("verify")
    monkeypatch.setitem(sys.modules, "fake_rotation", module)
    recorded.module = module
    return recorded


@dataclass
class FakeStack:
    running: list[str] = field(default_factory=list)
    unhealthy: list[str] = field(default_factory=list)
    recreated: list[list[str]] = field(default_factory=list)

    def running_services(self):
        return tuple(self.running)

    def recreate(self, services):
        self.recreated.append(list(services))

    def wait_healthy(self, services, timeout):
        return list(self.unhealthy)

    def exec_input(self, service, argv, *, input, user=None):
        return CommandResult(0)

    def run_input(self, service, argv, *, input):
        return CommandResult(0)


def service(name: str, **secrets) -> ServiceDefinition:
    env_vars = {}
    for var, rotate in secrets.items():
        env_vars[var] = {"secret": True}
        if rotate is not None:
            env_vars[var]["rotate"] = rotate
    return ServiceDefinition(name=name, description=name, env_vars=env_vars)


def write(root: Path, values: dict[str, str]) -> None:
    store.write_project_secrets(root / ".phlo", values, encrypt=False)


def plan(root, services, names=(), running=("db", "app"), environ=None):
    return rotation.plan_rotation(
        root, names, services=services, running=running, environ=environ or {}
    )


STATEFUL = {"apply": "fake_rotation:apply", "verify": "fake_rotation:verify"}


def test_declarations_are_validated():
    assert SecretRotation.parse("x", "restart") == SecretRotation()
    assert SecretRotation.parse("x", {"refuse": "no"}).refuse == "no"
    for bad in ("reload", {}, {"apply": "no-colon"}, {"refuse": "x", "impact": "y"}, {"other": 1}):
        with pytest.raises(ValueError):
            SecretRotation.parse("x", bad)
    with pytest.raises(ValueError, match="rotate"):
        service("db", PW={"apply": "not a target"})


def test_issued_elsewhere_secrets_are_not_phlos_to_rotate():
    definition = ServiceDefinition(
        name="idp",
        description="",
        env_vars={"CLIENT": {"secret": True, "generate": False}, "PORT": {"default": 1}},
    )
    assert definition.rotations == {}


def test_plan_follows_each_services_declaration(root):
    write(root, {"PW": "a", "KEY": "b", "HASH": "c", "TOKEN": "d", "SHELL": "e", "NEW": ""})
    services = [
        service("db", PW=STATEFUL, HASH={"refuse": "rows would stop joining"}),
        service("app", KEY="restart", TOKEN=None, SHELL="restart", NEW="restart"),
    ]

    result = plan(root, services, environ={"SHELL": "from-shell"})

    actions = {item.name: (item.action, item.reason) for item in result.secrets}
    assert actions["PW"] == ("apply", None)
    assert actions["KEY"] == ("restart", None)
    assert actions["HASH"] == ("refuse", "rows would stop joining")
    assert actions["TOKEN"][1] == "app does not declare how to rotate it"
    assert "set in your shell" in actions["SHELL"][1]
    assert "no value yet" in actions["NEW"][1]
    assert not result.blockers


def test_a_credential_kept_by_a_stopped_service_is_not_rotated(root):
    write(root, {"PW": "a"})
    result = plan(root, [service("db", PW=STATEFUL)], running=("app",))
    assert result.secrets[0].action == "refuse"
    assert "db keeps it in its own data and is not running" in result.secrets[0].reason
    # One that only checks the new value has to run too, or everything restarts for nothing.
    checks = service("db", PW={"verify": "fake_rotation:verify"})
    result = plan(root, [checks], running=("app",))
    assert (result.secrets[0].action, result.secrets[0].waits_for) == ("refuse", ("db",))
    assert plan(root, [checks]).secrets[0].action == "restart"


def test_a_service_that_does_not_work_keeps_its_credential(root):
    write(root, {"PW": "a", "KEY": "b"})
    services = [service("db", PW=STATEFUL), service("app", KEY="restart")]
    result = rotation.plan_rotation(
        root, services=services, running=("db", "app"), broken=("db",), environ={}
    )
    actions = {item.name: item for item in result.secrets}
    assert actions["PW"].action == "refuse"
    assert actions["PW"].waits_for == ("db",)
    assert actions["KEY"].action == "restart"
    assert result.broken == ("db",)


def test_nobody_waits_for_a_service_that_was_broken_before(root):
    write(root, {"KEY": "old"})
    waited: list[list[str]] = []

    class Stack(FakeStack):
        def wait_healthy(self, services, timeout):
            waited.append(list(services))
            return []

    stack = Stack(running=["app", "loop"])
    broken_plan = rotation.plan_rotation(
        root,
        services=[service("app", KEY="restart")],
        running=("app", "loop"),
        broken=("loop",),
        environ={},
    )
    rotation.rotate(root, broken_plan, stack=stack, generate=lambda _name: "new")
    # It is replaced all the same: it needs the new value once it works again.
    assert stack.recreated == [["app", "loop"]]
    assert waited == [["app"]]


def test_a_rotation_that_is_undone_leaves_the_secret_as_old_as_it_was(root, calls):
    write(root, {"PW": "old"})
    set_secret_ages(root / ".phlo", {"PW": "2026-01-01T00:00:00+00:00"})
    calls.module.fail.add(("verify", "PW"))
    services = [service("db", PW=STATEFUL)]
    with pytest.raises(rotation.RotationError, match="was undone"):
        rotation.rotate(root, plan(root, services), stack=FakeStack(["db"]), generate=lambda n: "n")
    assert secret_ages(root / ".phlo") == {"PW": "2026-01-01T00:00:00+00:00"}
    calls.module.fail.clear()
    rotation.rotate(root, plan(root, services), stack=FakeStack(["db"]), generate=lambda n: "n")
    assert secret_ages(root / ".phlo")["PW"] > "2026-01-02"


def test_unknown_names_are_refused(root):
    write(root, {"PW": "a"})
    with pytest.raises(rotation.RotationError, match="GITHUB_TOKEN: not a generated secret"):
        plan(root, [service("db", PW=STATEFUL)], names=("GITHUB_TOKEN",))


def test_rotation_applies_restarts_verifies_and_cleans_up(root, calls):
    write(root, {"PW": "old-pw", "KEY": "old-key", "OTHER": "kept"})
    services = [service("db", PW=STATEFUL), service("app", KEY="restart")]
    stack = FakeStack(running=["db", "app"])
    restarted: list[list[str]] = []

    result = rotation.rotate(
        root,
        plan(root, services),
        stack=stack,
        generate=lambda name: f"new-{name}",
        after_restart=lambda names: restarted.append(list(names)),
    )

    assert result.rotated == ["PW", "KEY"]
    assert calls == [
        ("apply", "PW", "old-pw", "new-PW", "db"),
        ("verify", "PW", "old-pw", "new-PW", "db"),
    ]
    assert stack.recreated == [["db", "app"]]
    assert restarted == [["db", "app"]]
    assert store.read_project_secrets(root / ".phlo") == {
        "PW": "new-PW",
        "KEY": "new-KEY",
        "OTHER": "kept",
    }
    assert not (root / rotation.JOURNAL).exists()


def test_a_rotated_secret_keeps_its_declared_format(root):
    write(root, {"KMS": "phlo-minio-key:old"})
    definition = ServiceDefinition(
        name="app",
        description="app",
        env_vars={
            "KMS": {
                "secret": True,
                "generate": {"format": "phlo-minio-key:{base64:32}"},
                "rotate": "restart",
            }
        },
    )

    rotation.rotate(root, plan(root, [definition]), stack=FakeStack(running=["app"]))

    value = store.read_project_secrets(root / ".phlo")["KMS"]
    assert value.startswith("phlo-minio-key:") and value != "phlo-minio-key:old"
    assert len(base64.b64decode(value.removeprefix("phlo-minio-key:"))) == 32


def test_a_failed_apply_undoes_what_was_already_changed(root, calls):
    write(root, {"A": "old-a", "B": "old-b"})
    calls.module.fail.add(("apply", "B", "new-B"))
    services = [service("db", A=STATEFUL), service("app", B=STATEFUL)]
    stack = FakeStack(running=["db", "app"])

    with pytest.raises(rotation.RotationError, match="failed and was undone"):
        rotation.rotate(root, plan(root, services), stack=stack, generate=lambda n: f"new-{n}")

    assert calls == [
        ("apply", "A", "old-a", "new-A", "db"),
        ("apply", "B", "old-b", "new-B", "app"),
        # B may have changed before failing, so it is changed back too.
        ("apply", "B", "new-B", "old-b", "app"),
        ("apply", "A", "new-A", "old-a", "db"),
    ]
    assert store.read_project_secrets(root / ".phlo") == {"A": "old-a", "B": "old-b"}
    assert stack.recreated == [["db", "app"]]
    assert not (root / rotation.JOURNAL).exists()


def test_unhealthy_services_after_the_restart_undo_the_rotation(root, calls):
    write(root, {"PW": "old"})
    stack = FakeStack(running=["db"], unhealthy=["db"])

    with pytest.raises(rotation.RotationError, match="did not become healthy: db"):
        rotation.rotate(
            root, plan(root, [service("db", PW=STATEFUL)]), stack=stack, generate=lambda n: "new"
        )

    assert ("apply", "PW", "new", "old", "db") in calls
    assert store.read_project_secrets(root / ".phlo") == {"PW": "old"}
    assert stack.recreated == [["db", "app"], ["db", "app"]]


def test_when_undo_fails_both_values_are_kept_for_rollback(root, calls):
    write(root, {"PW": "old"})
    calls.module.fail.update({("verify", "PW"), ("apply", "PW", "old")})
    stack = FakeStack(running=["db"])

    with pytest.raises(rotation.RotationError, match="--rollback"):
        rotation.rotate(
            root, plan(root, [service("db", PW=STATEFUL)]), stack=stack, generate=lambda n: "new"
        )

    values = store.read_project_secrets(root / ".phlo")
    assert values == {"PW": "new", PREVIOUS + "PW": "old"}
    assert (root / rotation.JOURNAL).is_file()
    # A later run is blocked until the rotation is rolled back.
    assert plan(root, [service("db", PW=STATEFUL)]).blockers

    calls.module.fail.clear()
    assert rotation.rollback(root, stack=stack) == ["PW"]
    assert calls[-1] == ("apply", "PW", "new", "old", "db")
    assert store.read_project_secrets(root / ".phlo") == {"PW": "old"}
    assert not (root / rotation.JOURNAL).exists()


def test_a_failed_revert_of_the_inflight_step_keeps_both_values(root, calls):
    write(root, {"PW": "old"})
    # The apply fails, and so does changing it back: it may hold the new value.
    calls.module.fail.update({("apply", "PW", "new"), ("apply", "PW", "old")})
    stack = FakeStack(running=["db"])

    with pytest.raises(rotation.RotationError, match="--rollback"):
        rotation.rotate(
            root, plan(root, [service("db", PW=STATEFUL)]), stack=stack, generate=lambda n: "new"
        )

    assert store.read_project_secrets(root / ".phlo") == {"PW": "new", PREVIOUS + "PW": "old"}
    assert (root / rotation.JOURNAL).is_file()


def test_a_failed_write_of_the_new_values_leaves_no_record(root, calls, monkeypatch):
    write(root, {"PW": "old"})

    def refuse(*_args, **_kwargs):
        raise rotation.RotationError("no age key")

    monkeypatch.setattr(rotation, "_write", refuse)
    with pytest.raises(rotation.RotationError, match="no age key"):
        rotation.rotate(
            root,
            plan(root, [service("db", PW=STATEFUL)]),
            stack=FakeStack(running=["db"]),
            generate=lambda n: "new",
        )
    assert not (root / rotation.JOURNAL).exists()
    assert calls == []


def test_an_interrupted_rotation_rolls_back_from_its_record(root, calls):
    write(root, {"PW": "old"})

    class Interrupted(FakeStack):
        def recreate(self, services):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        rotation.rotate(
            root,
            plan(root, [service("db", PW=STATEFUL)]),
            stack=Interrupted(running=["db"]),
            generate=lambda n: "new",
        )
    # The undo itself was interrupted here too: simulate a crash leaving the record.
    write(root, {"PW": "new", PREVIOUS + "PW": "old"})
    rotation._save_journal(
        root,
        {
            "names": ["PW"],
            "running_services": ["db"],
            "applied": [["PW", "db", "fake_rotation:apply"]],
            "applying": None,
        },
    )
    assert rotation.rollback(root, stack=FakeStack(running=["db"])) == ["PW"]
    assert store.read_project_secrets(root / ".phlo") == {"PW": "old"}


def test_encrypted_secrets_rotate_under_a_new_data_key(root, calls, key_file):
    store.write_project_secrets(root / ".phlo", {"KEY": "old"}, encrypt=True)
    before = (root / ".phlo" / "secrets.sops.env").read_text()

    rotation.rotate(
        root,
        plan(root, [service("app", KEY="restart")], running=()),
        stack=FakeStack(),
        generate=lambda n: "new",
    )

    after = (root / ".phlo" / "secrets.sops.env").read_text()
    assert store.read_project_secrets(root / ".phlo") == {"KEY": "new"}
    assert "new" not in after.split("sops_")[0].replace("KEY=ENC", "")
    data_key = [
        line for line in before.splitlines() if line.startswith("sops_age__list_0__map_enc")
    ]
    assert data_key != [
        line for line in after.splitlines() if line.startswith("sops_age__list_0__map_enc")
    ]


def test_services_never_receive_a_rotations_old_values():
    assert store.service_secrets({"PW": "new", PREVIOUS + "PW": "old"}) == {"PW": "new"}


def test_cli_dry_run_and_refusal_of_a_named_secret(root, monkeypatch):
    from phlo.cli.commands.secrets import secrets_group

    write(root, {"PW": "a", "HASH": "b"})
    services = [service("db", PW=STATEFUL, HASH={"refuse": "rows would stop joining"})]
    real_plan = rotation.plan_rotation
    monkeypatch.setattr(
        rotation,
        "plan_rotation",
        lambda r, names: real_plan(r, names, services=services, running=("db",), environ={}),
    )
    monkeypatch.chdir(root)
    runner = CliRunner()

    dry = runner.invoke(secrets_group, ["rotate", "--dry-run"])
    assert dry.exit_code == 0, dry.output
    assert "PW: changed in db, then services restarted with it" in dry.output
    assert "HASH: not rotated: rows would stop joining" in dry.output
    assert "Dry run: nothing changed." in dry.output
    assert store.read_project_secrets(root / ".phlo") == {"PW": "a", "HASH": "b"}

    refused = runner.invoke(secrets_group, ["rotate", "HASH", "--yes"])
    assert refused.exit_code != 0
    assert "Cannot rotate HASH" in refused.output


def test_every_bundled_generated_secret_declares_how_it_rotates():
    import importlib

    from phlo.plugins.discovery.services import ServiceDiscovery

    undeclared = []
    for definition in ServiceDiscovery().discover().values():
        for name, declared in definition.rotations.items():
            if declared is None:
                undeclared.append(f"{definition.name}.{name}")
                continue
            for target in filter(None, (declared.apply, declared.verify)):
                module, _, function = target.partition(":")
                assert callable(getattr(importlib.import_module(module), function)), target
    assert undeclared == []


@pytest.mark.parametrize("bring_up", ["start", "recreate"])
def test_services_phlo_replaces_are_recorded_as_asked_for(monkeypatch, bring_up):
    asked: list[list[str]] = []

    class Asked:
        def __init__(self, _action, services):
            asked.append(services)

        def __enter__(self):
            return self

        def __exit__(self, *_raised):
            return None

    monkeypatch.setattr(rotation, "Asked", Asked)
    stack = object.__new__(rotation.RotationStack)
    monkeypatch.setattr(stack, "profiles_for", lambda _services: ())
    monkeypatch.setattr(stack, "_compose", lambda *_args: [])
    monkeypatch.setattr(stack, "_run_input", lambda *_args: types.SimpleNamespace(returncode=0))

    getattr(stack, bring_up)(["trino"])

    assert asked == [["trino"]]
