"""`phlo upgrade` plans without side effects, applies behind a backup and rolls back."""

from __future__ import annotations

import io
import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from phlo.config.migrations import plan_config_migration
from phlo.config.project import load_project_model
from phlo.config.project_file import read_project_files, write_changes
from phlo.operations.generated_stack import GeneratedStackPlan, digest
from phlo.plugins.discovery._service_definition import ServiceUpgradePolicy
from phlo.process_lock import hold_lock, lock_is_free
from phlo.upgrade import engine
from phlo.upgrade.engine import (
    CommandResult,
    DriverMismatch,
    UpgradeContext,
    UpgradeError,
    apply_upgrade,
    load_journal,
    load_plan,
    plan_upgrade,
    rollback_upgrade,
    upgrade_history,
)
from phlo.upgrade.migrations import (
    DataAdoption,
    DataReload,
    UpgradeMigration,
    discover_adoptions,
    discover_migrations,
)
from phlo.upgrade.overview import _past, note_newest, overview

OLD = {"phlo": "0.19.0", "phlo-dagster": "0.19.0"}
ADOPTIONS = (
    DataAdoption(
        id="catalog.data",
        service="catalog-db",
        path="/var/lib/catalog",
        volume="catalog-data",
        description="the catalogue",
    ),
)
NEW = {"phlo": "0.20.0", "phlo-dagster": "0.20.0"}
COMPOSE_OLD = "services:\n  dagster:\n    image: phlo-dagster:0.19.0\n"
COMPOSE_NEW = "services:\n  dagster:\n    image: phlo-dagster:0.20.0\n"


def _lock(packages: dict[str, str]) -> str:
    return "".join(
        f'[[package]]\nname = "{name}"\nversion = "{version}"\n\n'
        for name, version in {"pandas": "2.2.0", **packages}.items()
    )


def _stack_plan(
    root: Path,
    *,
    conflict: bool = False,
    migrations: Sequence[str] = (),
    extra: bool = False,
    images: dict[str, tuple[str, str]] | None = None,
) -> str:
    compose = root / ".phlo" / "docker-compose.yml"
    before = digest(compose.read_bytes())
    extra_files = (
        (
            {
                "path": ".phlo/unreviewed.yml",
                "before": None,
                "after": digest(b"x"),
                "mode": 0o644,
                "state": "create",
            },
        )
        if extra
        else ()
    )
    return GeneratedStackPlan(
        project=str(root),
        source_distributions=OLD,
        distributions=NEW,
        images={"dagster": ("phlo-dagster:0.19.0", "phlo-dagster:0.20.0"), **(images or {})},
        inputs={"phlo.yaml": digest((root / "phlo.yaml").read_bytes())},
        candidate_files={".phlo/docker-compose.yml": COMPOSE_NEW},
        files=(
            {
                "path": ".phlo/docker-compose.yml",
                "before": before,
                "after": digest(COMPOSE_NEW.encode()),
                "mode": 0o644,
                "state": "conflict" if conflict else "replace",
            },
            *extra_files,
        ),
        new_companions=(),
        restart_order=("dagster",),
        migrations=tuple(migrations),
    ).model_dump_json()


class FakeWorld:
    """The project's tools: uv, the project's phlo and the driver's phlo."""

    def __init__(self, root: Path, stack: FakeStack) -> None:
        self.root = root
        self.stack = stack
        self.calls: list[tuple[str, ...]] = []
        self.fail: dict[str, CommandResult] = {}
        self.stack_conflict = False
        self.stack_migrations: tuple[str, ...] = ()
        self.project_renders_extra = False
        self.stack_images: dict[str, tuple[str, str]] = {}

    def __call__(
        self, argv: Sequence[str], *, cwd: Path, timeout: float | None = None
    ) -> CommandResult:
        argv = tuple(argv)
        self.calls.append(argv)
        key = self._key(argv)
        if key in self.fail:
            return self.fail.pop(key)
        if key == "uv lock":
            (cwd / "uv.lock").write_text(_lock(NEW))
        elif key == "services upgrade --dry-run":
            Path(argv[-1]).write_text(
                _stack_plan(
                    self.root,
                    conflict=self.stack_conflict,
                    migrations=self.stack_migrations,
                    extra=self.project_renders_extra and argv[0] == "uv",
                    images=self.stack_images,
                )
            )
        elif key == "services stop":
            self.stack.running.clear()
        elif key == "services start":
            self.stack.running = set(self.stack.running_before)
        elif key == "migrate config":
            # What the project's `phlo migrate config --write --expect-sha256` does.
            migration = plan_config_migration(read_project_files(self.root).texts)
            assert migration.new_sha256 == argv[argv.index("--expect-sha256") + 1]
            write_changes(self.root, migration.changes)
        elif key == "services upgrade --apply":
            (self.root / ".phlo" / "docker-compose.yml").write_text(COMPOSE_NEW)
            receipts = self.root / ".phlo" / "upgrade-backups" / argv[argv.index("--confirm") + 1]
            receipts.mkdir(parents=True)
            (receipts / "receipt.json").write_text("{}")
        return CommandResult(0, "ok", "")

    @staticmethod
    def _key(argv: tuple[str, ...]) -> str:
        if argv[:2] == ("uv", "lock"):
            return "uv lock"
        if argv[:2] == ("uv", "sync"):
            return "uv sync"
        if argv[-3:-1] == ("--write", "--expect-sha256") and "migrate" in argv:
            return "migrate config"
        if "services" in argv:
            index = argv.index("services")
            action = argv[index + 1]
            if action == "upgrade":
                return f"services upgrade {argv[index + 2]}"
            return f"services {action}"
        return " ".join(argv)

    def call_keys(self) -> list[str]:
        return [self._key(call) for call in self.calls]


class FakeStack:
    def __init__(self, running: Sequence[str] = ("dagster", "postgres", "trino")) -> None:
        self.running = set(running)
        self.counts: dict[str, int] | None = {"raw.events": 2}
        self.counts_after: list[dict[str, int] | None] = []
        self.unhealthy: list[str] = []
        self.oneoff: dict[tuple[str, ...], list[int]] = {}
        self.oneoff_stdout: dict[tuple[str, ...], str] = {}
        self.events: list[str] = []
        self.running_before = set(running)
        self.adoptable: set[str] = set()
        self.logs: dict[str, list[str]] = {}

    def running_services(self) -> tuple[str, ...]:
        return tuple(sorted(self.running))

    def created_services(self) -> tuple[str, ...]:
        return tuple(sorted(self.running | set(self.unhealthy)))

    def profiles_for(self, services: Sequence[str]) -> tuple[str, ...]:
        return ("api",) if "phlo-api" in services else ()

    def stop_all(self) -> None:
        self.events.append("stop_all")
        self.running.clear()

    def wait_healthy(self, services: Sequence[str], timeout: float) -> list[str]:
        return [name for name in self.unhealthy if name in services]

    def run_oneoff(
        self, service: str, argv: Sequence[str], profiles: Sequence[str]
    ) -> CommandResult:
        self.events.append(f"run {service} {' '.join(argv)}")
        codes = self.oneoff.get(tuple(argv), [0])
        code = codes.pop(0) if len(codes) > 1 else codes[0]
        return CommandResult(code, self.oneoff_stdout.get(tuple(argv), ""), "boom")

    def stop_services(self, services: Sequence[str], profiles: Sequence[str]) -> None:
        self.events.append(f"stop {','.join(services)}")

    def start_services(self, services: Sequence[str], profiles: Sequence[str]) -> None:
        self.events.append(f"start {','.join(services)}")

    def exec(self, service: str, argv: Sequence[str]) -> CommandResult:
        raise AssertionError("not used")

    def last_words(self, service: str) -> list[str]:
        return self.logs.get(service, [])

    def adopt(self, adoption: DataAdoption) -> bool:
        self.events.append(f"adopt {adoption.id}")
        return adoption.id in self.adoptable

    def table_counts(self) -> dict[str, int] | None:
        if self.counts_after:
            return self.counts_after.pop(0)
        return self.counts


class FakeBackups:
    def __init__(self) -> None:
        self.created: list[str] = []
        self.restored: list[str] = []
        self.fail_create = False
        self.fail_restore = False
        self.fresh_restores: list[bool] = []
        self.restore_options: list[dict] = []
        self.replaced: list[str] = []
        self.fail_replace = False

    def create(self, root: Path, reason: str) -> str:
        if self.fail_create:
            raise RuntimeError("disk full")
        # The real backup reads the project with this release, before the
        # phlo.yaml rewrite, so an older format must still load here.
        load_project_model(root)
        self.created.append(reason)
        return "20261202T000000Z-abcdef"

    def restore(self, root: Path, backup_id: str, *, options=None) -> None:
        fresh_postgres = bool((options or {}).get("fresh_postgres"))
        if self.fail_restore:
            raise RuntimeError("restore exploded")
        load_project_model(root)
        self.restored.append(backup_id)
        self.fresh_restores.append(fresh_postgres)

    def steps(self, *, running: bool) -> list[str]:
        return ["Copy the databases", "Start the services"] if running else ["Copy the databases"]

    def reload(self, root: Path, backup_id: str, reload) -> dict:
        self.replaced.append(backup_id)
        if self.fail_replace:
            raise RuntimeError("pg_restore failed")
        return {"kept_volumes": ["lakehouse_postgres-data-before-x"], "to_version": "19.0"}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "lakehouse"
    (root / ".phlo").mkdir(parents=True)
    (root / "phlo.yaml").write_text("format_version: 2\nname: lakehouse\n")
    (root / "pyproject.toml").write_text('[project]\nname = "lakehouse"\n')
    (root / "uv.lock").write_text(_lock(OLD))
    (root / ".phlo" / "docker-compose.yml").write_text(COMPOSE_OLD)
    # Releases since 0.19.0 record the files they generated.
    (root / ".phlo" / "upgrade-baseline.json").write_text('{"files": {}}')
    return root


@pytest.fixture
def stack() -> FakeStack:
    return FakeStack()


@pytest.fixture
def world(project: Path, stack: FakeStack) -> FakeWorld:
    return FakeWorld(project, stack)


@pytest.fixture
def backups() -> FakeBackups:
    return FakeBackups()


@pytest.fixture
def migrations() -> tuple[UpgradeMigration, ...]:
    return (
        UpgradeMigration(
            id="api.004",
            service="phlo-api",
            description="api schema",
            check=("check",),
            apply=("apply",),
        ),
        UpgradeMigration(
            id="dagster.instance",
            service="dagster",
            description="dagster storage",
            apply=("dagster", "instance", "migrate"),
            stop=("trino", "not-running"),
        ),
    )


POLICIES = {
    "postgres": ServiceUpgradePolicy(
        retain_storage=True,
        image_change="same-major",
        label="PostgreSQL",
        major_change="reload-from-backup",
    )
}
RELOADS = {
    "postgres": DataReload(
        service="postgres",
        reload=lambda root, backup_id, progress: {},
        restore_options={"fresh_postgres": True},
    )
}


def _ctx(project, world, stack, backups, migrations, **overrides) -> UpgradeContext:
    installed = overrides.pop("installed", NEW)
    return UpgradeContext(
        root=project,
        run=world,
        stack=stack,
        backups=backups,
        migrations=migrations,
        adoptions=overrides.pop("adoptions", ADOPTIONS),
        policies=overrides.pop("policies", POLICIES),
        reloads=overrides.pop("reloads", RELOADS),
        prefix=overrides.pop("prefix", "/opt/uv-tools/phlo"),
        installed=installed.get,
        uv="uv",
        python="python",
        **overrides,
    )


@pytest.fixture
def ctx(project, world, stack, backups, migrations) -> UpgradeContext:
    return _ctx(project, world, stack, backups, migrations)


def test_plan_reviews_packages_files_and_services_without_changing_the_project(
    ctx, project, world
) -> None:
    before = {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}

    plan = plan_upgrade(ctx)

    assert (plan.from_version, plan.to_version) == ("0.19.0", "0.20.0")
    assert plan.target == NEW
    assert plan.images == {"dagster": ["phlo-dagster:0.19.0", "phlo-dagster:0.20.0"]}
    assert [change["path"] for change in plan.stack_changes] == [".phlo/docker-compose.yml"]
    assert plan.running_services == ["dagster", "postgres", "trino"]
    # phlo-api is not in this stack, so its migration is not part of the plan.
    assert plan.migrations == ["dagster.instance"]
    assert plan.blockers == []
    lock_call = next(call for call in world.calls if call[:2] == ("uv", "lock"))
    assert lock_call.count("--upgrade-package") == 2
    after = {
        path: path.read_bytes()
        for path in project.rglob("*")
        if path.is_file() and ".phlo/upgrades" not in path.as_posix()
    }
    assert after == before
    saved = project / ".phlo" / "upgrades" / plan.token
    assert (saved / "plan.json").stat().st_mode & 0o777 == 0o600
    assert (project / ".phlo" / "upgrades").stat().st_mode & 0o777 == 0o700
    assert (saved / "project" / "uv.lock").read_text() == _lock(NEW)
    assert not list((project / ".phlo" / "upgrades").glob("staging-*"))


def test_plan_pins_the_requested_release(ctx, world) -> None:
    plan_upgrade(ctx, to="0.20.0")
    lock_call = next(call for call in world.calls if call[:2] == ("uv", "lock"))
    assert "phlo==0.20.0" in lock_call


def test_plan_refuses_a_project_without_a_lock(ctx, project) -> None:
    (project / "uv.lock").unlink()
    with pytest.raises(UpgradeError, match="missing uv.lock") as caught:
        plan_upgrade(ctx)
    assert "uv sync" in (caught.value.hint or "")


def test_plan_refuses_when_already_current(ctx, world) -> None:
    world.fail["uv lock"] = CommandResult(0)
    with pytest.raises(UpgradeError, match="nothing to upgrade"):
        plan_upgrade(ctx)


def test_plan_refuses_a_downgrade(ctx, project, world) -> None:
    (project / "uv.lock").write_text(_lock({"phlo": "0.21.0"}))
    with pytest.raises(UpgradeError, match="older than the installed"):
        plan_upgrade(ctx)


def test_plan_reports_an_unresolvable_release(ctx, world) -> None:
    world.fail["uv lock"] = CommandResult(1, "", "No solution found for phlo==9.9.9")
    with pytest.raises(UpgradeError, match="No solution found"):
        plan_upgrade(ctx, to="9.9.9")


@pytest.mark.parametrize(
    "overrides",
    [
        {"installed": OLD},
        {"installed": {"phlo": "0.20.0"}},
        {"prefix": "PROJECT/.venv"},
    ],
    ids=["old-release", "missing-plugin", "project-venv"],
)
def test_plan_hands_over_to_an_isolated_target_driver(
    project, world, stack, backups, migrations, overrides
) -> None:
    if "prefix" in overrides:
        overrides["prefix"] = str(project / ".venv")
    ctx = _ctx(project, world, stack, backups, migrations, **overrides)
    with pytest.raises(DriverMismatch) as caught:
        plan_upgrade(ctx)
    assert caught.value.packages == NEW
    assert "services upgrade --dry-run" not in world.call_keys()


def test_plan_blocks_on_edited_generated_files_and_provider_migrations(ctx, world) -> None:
    world.stack_conflict = True
    world.stack_migrations = ("Run phlo minio migrate-image first",)
    plan = plan_upgrade(ctx)
    assert len(plan.blockers) == 2
    assert "edited since it was generated" in plan.blockers[0]
    with pytest.raises(UpgradeError, match="blockers"):
        apply_upgrade(ctx, plan.token)


def test_apply_backs_up_first_then_swaps_packages_files_and_stack(
    ctx, project, world, stack, backups
) -> None:
    plan = plan_upgrade(ctx)
    world.calls.clear()
    stack.oneoff[("check",)] = [1, 0]
    stack.running.add("phlo-api")
    stack.running_before.add("phlo-api")

    journal = apply_upgrade(ctx, plan.token)

    assert journal.state == "applied"
    assert backups.created == ["before upgrade 0.19.0 -> 0.20.0"]
    assert journal.backup_id == "20261202T000000Z-abcdef"
    assert world.call_keys() == [
        "services stop",
        "uv sync",
        "services upgrade --dry-run",
        "services upgrade --apply",
        "services start",
        "services start",
        "services start",
    ]
    # Migrations run against the database alone, before any writer starts.
    assert world.calls[4][-2:] == ("--service", "postgres")
    assert world.calls[-1][-2:] == ("--profile", "api")
    stop = world.calls[0]
    assert stop[:5] == ("uv", "run", "--frozen", "--no-sync", "phlo")
    assert stop[-2:] == ("--profile", "api")
    assert (project / "uv.lock").read_text() == _lock(NEW)
    assert (project / ".phlo" / "docker-compose.yml").read_text() == COMPOSE_NEW
    assert stack.events == [
        "adopt catalog.data",
        "run phlo-api check",
        "run phlo-api apply",
        "run phlo-api check",
        "run dagster dagster instance migrate",
    ]
    assert journal.migrations == [
        {"id": "api.004", "outcome": "applied"},
        {"id": "dagster.instance", "outcome": "applied"},
    ]
    assert load_journal(project, plan.token).state == "applied"
    assert lock_is_free(project / ".phlo" / "upgrades" / engine.LOCK_NAME)
    assert upgrade_history(project)[-1]["state"] == "applied"
    # Applying again is a no-op.
    world.calls.clear()
    assert apply_upgrade(ctx, plan.token).state == "applied"
    assert world.calls == []


def test_apply_skips_migrations_for_services_that_were_not_running(ctx, stack) -> None:
    plan = plan_upgrade(ctx)
    journal = apply_upgrade(ctx, plan.token)
    assert journal.migrations[0] == {
        "id": "api.004",
        "outcome": "skipped: service not in this stack",
    }


def test_a_stopped_stack_still_migrates_the_services_it_will_start(
    ctx, project, world, stack
) -> None:
    (project / ".phlo" / "docker-compose.yml").write_text(
        "services:\n  dagster: {}\n  phlo-api:\n    profiles: [api]\n"
    )
    stack.running.clear()
    stack.running_before.clear()
    plan = plan_upgrade(ctx)
    journal = apply_upgrade(ctx, plan.token)
    assert journal.migrations == [
        {"id": "api.004", "outcome": "skipped: service not in this stack"},
        {"id": "dagster.instance", "outcome": "applied"},
    ]


def test_apply_refuses_a_stale_plan_before_any_backup(ctx, project, backups) -> None:
    plan = plan_upgrade(ctx)
    (project / "pyproject.toml").write_text('[project]\nname = "edited"\n')
    with pytest.raises(UpgradeError, match="changed since this plan"):
        apply_upgrade(ctx, plan.token)
    assert backups.created == []


def test_apply_refuses_an_edited_plan(ctx, project) -> None:
    plan = plan_upgrade(ctx)
    path = project / ".phlo" / "upgrades" / plan.token / "plan.json"
    data = json.loads(path.read_text())
    data["target"]["phlo"] = "6.6.6"
    path.write_text(json.dumps(data))
    with pytest.raises(UpgradeError, match="was edited"):
        apply_upgrade(ctx, plan.token)


def test_a_failed_backup_changes_nothing(ctx, project, world, backups) -> None:
    plan = plan_upgrade(ctx)
    world.calls.clear()
    backups.fail_create = True
    with pytest.raises(UpgradeError, match="nothing was changed"):
        apply_upgrade(ctx, plan.token)
    assert world.calls == []
    assert load_journal(project, plan.token).state == "aborted"
    assert (project / "uv.lock").read_text() == _lock(OLD)

    backups.fail_create = False
    assert apply_upgrade(ctx, plan.token).state == "applied"


def test_a_failed_start_rolls_everything_back(ctx, project, world, stack, backups) -> None:
    plan = plan_upgrade(ctx)
    world.calls.clear()
    world.fail["services start"] = CommandResult(1, "", "dagster image failed to build")

    with pytest.raises(UpgradeError, match="rolled back to phlo 0.19.0") as caught:
        apply_upgrade(ctx, plan.token)

    assert "dagster image failed to build" in str(caught.value)
    assert world.call_keys() == [
        "services stop",
        "uv sync",
        "services upgrade --dry-run",
        "services upgrade --apply",
        "services start",
        "uv sync",
        "services start",
    ]
    assert (project / "uv.lock").read_text() == _lock(OLD)
    assert (project / ".phlo" / "docker-compose.yml").read_text() == COMPOSE_OLD
    # The generated-file receipt goes too, or a retry of this plan is refused.
    assert not (project / ".phlo" / "upgrade-backups").exists() or not any(
        (project / ".phlo" / "upgrade-backups").iterdir()
    )
    assert backups.restored == ["20261202T000000Z-abcdef"]
    journal = load_journal(project, plan.token)
    assert journal.state == "rolled_back"
    assert [step["step"] for step in journal.steps][-5:] == [
        "rollback-stop",
        "rollback-files",
        "rollback-packages",
        "rollback-data",
        "rollback-start",
    ]

    # The same plan can be retried after the cause is fixed.
    assert apply_upgrade(ctx, plan.token).state == "applied"


def test_generated_files_the_plan_did_not_review_are_refused(ctx, project, world) -> None:
    plan = plan_upgrade(ctx)
    world.project_renders_extra = True
    with pytest.raises(UpgradeError, match=r"did not review: .phlo/unreviewed.yml \(create\)"):
        apply_upgrade(ctx, plan.token)
    assert "services upgrade --apply" not in world.call_keys()
    assert (project / "uv.lock").read_text() == _lock(OLD)


def test_changed_row_counts_fail_verification_and_roll_back(ctx, project, stack) -> None:
    plan = plan_upgrade(ctx)
    stack.counts_after = [{"raw.events": 2}, {"raw.events": 0}, {"raw.events": 2}]
    with pytest.raises(UpgradeError, match=r"raw.events: 2 rows before, 0 after"):
        apply_upgrade(ctx, plan.token)
    assert load_journal(project, plan.token).state == "rolled_back"


def test_loads_that_come_in_during_an_upgrade_do_not_fail_it(ctx, stack, backups) -> None:
    plan = plan_upgrade(ctx)
    stack.counts_after = [{"raw.events": 2}, {"raw.events": 3, "raw.orders": 1}]
    assert apply_upgrade(ctx, plan.token).state == "applied"
    assert backups.restored == []


def test_a_failing_migration_check_rolls_back(ctx, project, stack, backups) -> None:
    plan = plan_upgrade(ctx)
    stack.running.add("phlo-api")
    stack.running_before.add("phlo-api")
    stack.oneoff[("check",)] = [2]
    with pytest.raises(UpgradeError, match="checking migration api.004 failed"):
        apply_upgrade(ctx, plan.token)
    # Nothing was migrated, so the rollback restores the backup and stack.
    assert stack.events[-1] == "stop_all"
    assert backups.restored == ["20261202T000000Z-abcdef"]


def test_trying_a_failed_upgrade_again_keeps_the_record_of_the_first(ctx, project, world) -> None:
    first = plan_upgrade(ctx)
    assert plan_upgrade(ctx).token == first.token
    world.fail["services start"] = CommandResult(1, "", "dagster image failed to build")
    with pytest.raises(UpgradeError):
        apply_upgrade(ctx, first.token)

    second = plan_upgrade(ctx)

    assert second.token != first.token
    assert [(item["token"], item["state"]) for item in upgrade_history(project)] == [
        (first.token, "rolled_back"),
        (second.token, "planned"),
    ]
    assert load_plan(project, second.token) == second


def test_no_rollback_leaves_the_failure_for_diagnosis(ctx, project, world, backups) -> None:
    plan = plan_upgrade(ctx)
    world.fail["uv sync"] = CommandResult(1, "", "resolver error")
    with pytest.raises(UpgradeError, match="phlo upgrade rollback"):
        apply_upgrade(ctx, plan.token, rollback_on_failure=False)
    assert backups.restored == []
    assert load_journal(project, plan.token).state == "failed"
    with pytest.raises(UpgradeError, match="is failed"):
        apply_upgrade(ctx, plan.token)

    journal = rollback_upgrade(ctx, plan.token, confirm=plan.token)
    assert journal.state == "rolled_back"
    assert (project / "uv.lock").read_text() == _lock(OLD)


def test_a_failed_rollback_says_what_is_intact(ctx, project, world, backups) -> None:
    plan = plan_upgrade(ctx)
    world.fail["services start"] = CommandResult(1, "", "boom")
    backups.fail_restore = True
    with pytest.raises(UpgradeError, match="so did the rollback") as caught:
        apply_upgrade(ctx, plan.token)
    assert "20261202T000000Z-abcdef" in (caught.value.hint or "")
    assert load_journal(project, plan.token).state == "rollback_failed"
    assert lock_is_free(project / ".phlo" / "upgrades" / engine.LOCK_NAME)


def test_manual_rollback_needs_confirmation_and_an_applied_upgrade(ctx, project) -> None:
    plan = plan_upgrade(ctx)
    with pytest.raises(UpgradeError, match="nothing to roll back"):
        rollback_upgrade(ctx, plan.token, confirm=plan.token)
    apply_upgrade(ctx, plan.token)
    with pytest.raises(UpgradeError, match="--confirm"):
        rollback_upgrade(ctx, plan.token, confirm="yes")
    assert rollback_upgrade(ctx, plan.token, confirm=plan.token).state == "rolled_back"
    assert (project / ".phlo" / "docker-compose.yml").read_text() == COMPOSE_OLD


def test_a_concurrent_run_is_refused(ctx, project) -> None:
    plan = plan_upgrade(ctx)
    with (
        hold_lock(project / ".phlo" / "upgrades" / engine.LOCK_NAME),
        pytest.raises(UpgradeError, match="another upgrade"),
    ):
        apply_upgrade(ctx, plan.token)


def test_an_upgrade_that_was_cut_off_can_be_undone(ctx, project, world, monkeypatch) -> None:
    plan = plan_upgrade(ctx)

    def power_cut(*_args):
        assert upgrade_history(project)[-1]["state"] == "in_progress"
        raise KeyboardInterrupt

    monkeypatch.setattr(engine, "_verify", power_cut)
    with pytest.raises(KeyboardInterrupt):
        apply_upgrade(ctx, plan.token)
    monkeypatch.undo()

    upgrade = overview(project)["upgrades"][0]
    assert (upgrade["state"], upgrade["can_go_back"]) == ("interrupted", True)
    assert rollback_upgrade(ctx, plan.token, confirm=plan.token).state == "rolled_back"
    assert (project / "uv.lock").read_text() == _lock(OLD)


def test_a_stopped_stack_is_left_stopped(project, backups, migrations) -> None:
    stack = FakeStack(running=())
    world = FakeWorld(project, stack)
    ctx = _ctx(project, world, stack, backups, migrations)
    plan = plan_upgrade(ctx)
    world.calls.clear()
    journal = apply_upgrade(ctx, plan.token)
    assert journal.table_counts is None
    assert world.call_keys()[0] == "uv sync"
    assert world.call_keys()[-1] == "services stop"


def test_discover_migrations_refuses_malformed_entries() -> None:
    migration = UpgradeMigration(id="a", service="s", description="d", apply=("x",))
    assert discover_migrations([(migration,)]) == (migration,)
    with pytest.raises(ValueError, match="duplicate"):
        discover_migrations([migration, (migration,)])
    with pytest.raises(TypeError, match="UpgradeMigration"):
        discover_migrations([object()])
    with pytest.raises(ValueError, match="needs an id"):
        UpgradeMigration(id="", service="s", description="d", apply=("x",))


def test_container_data_moves_onto_its_volume_before_the_stack_goes_down(ctx, world, stack) -> None:
    """Taking the old stack down would lose data kept inside a container."""
    plan = plan_upgrade(ctx)
    world.calls.clear()
    stack.adoptable.add("catalog.data")
    reported: list[str] = []
    ctx.report = reported.append

    apply_upgrade(ctx, plan.token)

    assert stack.events[0] == "adopt catalog.data"
    assert world.call_keys()[0] == "services stop"
    assert "Moved the catalogue onto the catalog-data volume" in reported


def test_discover_adoptions_refuses_malformed_entries() -> None:
    adoption = ADOPTIONS[0]
    assert discover_adoptions([(adoption,)]) == (adoption,)
    with pytest.raises(ValueError, match="duplicate"):
        discover_adoptions([adoption, (adoption,)])
    with pytest.raises(TypeError, match="DataAdoption"):
        discover_adoptions([object()])
    with pytest.raises(ValueError, match="absolute path"):
        DataAdoption(id="a", service="s", path="relative", volume="v", description="d")


def test_installed_providers_register_their_adoptions() -> None:
    ids = {adoption.id for adoption in discover_adoptions()}
    assert {"phlo-openmetadata.mysql-data", "phlo-openmetadata.search-data"} <= ids


def test_installed_providers_register_their_migrations() -> None:
    ids = {migration.id for migration in discover_migrations()}
    assert {
        "phlo-api.metadata-schema",
        "phlo-dagster.instance",
        "phlo-dagster.metadata-schema",
    } <= ids


def test_subprocess_runner_reports_missing_tools(tmp_path) -> None:
    result = engine.subprocess_runner(["definitely-not-a-phlo-tool"], cwd=tmp_path)
    assert result.returncode == 127


def test_a_project_named_like_a_phlo_package_is_not_upgraded(tmp_path) -> None:
    lock = tmp_path / "uv.lock"
    lock.write_text(
        _lock(OLD)
        + '[[package]]\nname = "phlo-lakehouse"\nversion = "0.1.0"\n'
        + 'source = { editable = "." }\n'
    )
    assert engine._phlo_packages(lock) == OLD


class _AdoptBackend:
    name = "docker"


def _adopt_stack(
    project, monkeypatch, *, volume_exists, containers, scheme="com.docker.compose", rm_fails=False
):
    """``containers`` maps a service to its container, running or stopped."""
    calls: list[tuple[str, ...]] = []

    def run(argv, cwd=None, timeout=None):
        calls.append(tuple(argv))
        if argv[1:3] == ["volume", "inspect"]:
            return CommandResult(0 if volume_exists else 1, "", "")
        if argv[1] == "ps":
            assert "--all" in argv
            service = next(
                (
                    arg.rsplit("=", 1)[1]
                    for arg in argv
                    if arg.startswith(f"label={scheme}.service=")
                ),
                None,
            )
            name = containers.get(service) if service else None
            return CommandResult(0, f"{name}\n" if name else "", "")
        if argv[1] == "inspect" and argv[-1] == "lake-postgres-1":
            return CommandResult(0, "postgres:18\n", "")
        if argv[1] == "inspect":
            return CommandResult(0, "catalog:1\n", "")
        if argv[1:3] == ["volume", "rm"] and rm_fails:
            return CommandResult(1, "", "volume is in use")
        return CommandResult(0, "", "")

    stack = engine.ComposeStack(project, run)
    monkeypatch.setattr(stack, "_backend", lambda: _AdoptBackend())
    monkeypatch.setattr(stack, "_project_name", lambda: "lake")
    return stack, calls


@pytest.mark.parametrize(
    ("volume_exists", "containers"),
    [(True, {"catalog-db": "lake-catalog-db-1"}), (False, {})],
    ids=["volume-exists", "no-container"],
)
def test_adoption_changes_nothing_when_there_is_nothing_to_move(
    project, monkeypatch, volume_exists, containers
) -> None:
    stack, calls = _adopt_stack(
        project, monkeypatch, volume_exists=volume_exists, containers=containers
    )
    assert stack.adopt(ADOPTIONS[0]) is False
    assert not any(
        call[1] in ("stop", "cp", "run") or call[1:3] == ("volume", "create") for call in calls
    )


class _Source:
    """A ``docker cp`` process that streams an archive and exits 0."""

    started: list[list[str]] = []

    def __init__(self, argv, **_kwargs) -> None:
        self.stdout = io.BytesIO(b"archive")
        self.stderr = io.BytesIO(b"")
        self.killed = False
        _Source.started.append(list(argv))

    def wait(self, timeout=None) -> int:
        return 0

    def poll(self):
        return None

    def kill(self) -> None:
        self.killed = True


def test_adoption_copies_the_container_into_a_compose_volume(project, monkeypatch) -> None:
    # The container may be stopped, and may hold the path on an anonymous
    # volume: either way its data is copied, as only a ps --all lookup finds it.
    stack, calls = _adopt_stack(
        project,
        monkeypatch,
        volume_exists=False,
        containers={"catalog-db": "lake-db-1", "postgres": "lake-postgres-1"},
    )
    piped: list[list[str]] = []
    _Source.started = piped

    def target(argv, **kwargs):
        piped.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(engine.subprocess, "Popen", _Source)
    monkeypatch.setattr(engine.subprocess, "run", target)

    assert stack.adopt(ADOPTIONS[0]) is True
    assert ("docker", "stop", "lake-db-1") in calls
    create = next(call for call in calls if call[1:3] == ("volume", "create"))
    assert "com.docker.compose.volume=catalog-data" in create
    assert create[-1] == "lake_catalog-data"
    assert piped[0] == ["docker", "cp", "lake-db-1:/var/lib/catalog/.", "-"]
    assert piped[1][-4:] == ["-C", "/volume", "-xpf", "-"]
    assert "lake_catalog-data:/volume" in piped[1]
    # The helper image is the stack's PostgreSQL image, which has tar.
    assert "postgres:18" in piped[1]
    assert ("docker", "volume", "rm", "lake_catalog-data") not in calls


def _failing_copy(monkeypatch) -> list[_Source]:
    sources: list[_Source] = []

    def start(argv, **kwargs):
        source = _Source(argv)
        sources.append(source)
        return source

    def target(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 3600)

    monkeypatch.setattr(engine.subprocess, "Popen", start)
    monkeypatch.setattr(engine.subprocess, "run", target)
    return sources


def test_adoption_removes_the_volume_when_the_copy_times_out(project, monkeypatch) -> None:
    stack, calls = _adopt_stack(
        project, monkeypatch, volume_exists=False, containers={"catalog-db": "lake-db-1"}
    )
    sources = _failing_copy(monkeypatch)

    with pytest.raises(subprocess.TimeoutExpired):
        stack.adopt(ADOPTIONS[0])
    # The helper container goes first, as it would otherwise hold the volume.
    helper = calls.index(("docker", "rm", "--force", "lake-adopt-catalog-data"))
    assert calls.index(("docker", "volume", "rm", "lake_catalog-data")) > helper
    assert sources[0].killed


def test_adoption_fails_loudly_when_a_partial_volume_stays(project, monkeypatch) -> None:
    stack, _calls = _adopt_stack(
        project,
        monkeypatch,
        volume_exists=False,
        containers={"catalog-db": "lake-db-1"},
        rm_fails=True,
    )
    _failing_copy(monkeypatch)

    with pytest.raises(engine.UpgradeError, match="docker volume rm lake_catalog-data"):
        stack.adopt(ADOPTIONS[0])


def test_adoption_finds_podman_compose_containers(project, monkeypatch) -> None:
    stack, calls = _adopt_stack(
        project,
        monkeypatch,
        volume_exists=False,
        containers={"catalog-db": "lake_catalog-db_1"},
        scheme="io.podman.compose",
    )
    _Source.started = []
    monkeypatch.setattr(engine.subprocess, "Popen", _Source)
    monkeypatch.setattr(
        engine.subprocess, "run", lambda argv, **_: subprocess.CompletedProcess(argv, 0, b"", b"")
    )

    assert stack.adopt(ADOPTIONS[0]) is True
    assert ("docker", "stop", "lake_catalog-db_1") in calls


METADATA = UpgradeMigration(
    id="phlo-api.metadata-schema",
    service="phlo-api",
    description="metadata schema",
    check=("schema", "--check"),
    apply=("schema", "--apply"),
)


def _schema_state(state: str) -> str:
    component = {"component": "phlo-api", "current": 4, "head": 5, "pending": [5]}
    if state == "current":
        component.update(current=5, pending=[])
    return "entrypoint noise\n" + json.dumps({"state": state, "components": [component]})


def test_metadata_status_reads_the_check_of_each_image_in_the_stack(
    project, world, stack, backups
) -> None:
    ctx = _ctx(project, world, stack, backups, (METADATA,))
    stack.running.add("phlo-api")
    stack.oneoff[("schema", "--check")] = [1]
    stack.oneoff_stdout[("schema", "--check")] = _schema_state("pending")

    status = engine.metadata_schema_status(ctx)

    assert status["state"] == "pending"
    assert status["components"][0]["pending"] == [5]
    assert world.calls == []  # postgres was already running
    assert backups.created == []


def test_metadata_status_refuses_a_stack_without_the_migration(
    project, world, stack, backups
) -> None:
    ctx = _ctx(project, world, stack, backups, (METADATA,))
    with pytest.raises(UpgradeError, match="no service in this stack"):
        engine.metadata_schema_status(ctx)


def test_migrate_metadata_backs_up_stops_writers_applies_and_restarts(
    project, world, stack, backups
) -> None:
    ctx = _ctx(project, world, stack, backups, (METADATA,))
    stack.running.add("phlo-api")
    stack.running_before.add("phlo-api")
    stack.oneoff[("schema", "--check")] = [1, 1, 0]
    stack.oneoff_stdout[("schema", "--check")] = _schema_state("pending")

    result = engine.migrate_metadata_schema(ctx)

    assert result["state"] == "applied"
    assert backups.created == ["before metadata schema migration"]
    # Stop everything, start only postgres for the migration, then the stack.
    assert world.call_keys() == [
        "services stop",
        "services start",
        "services start",
        "services start",
    ]
    assert world.calls[1][-2:] == ("--service", "postgres")
    assert stack.events == [
        "run phlo-api schema --check",
        "run phlo-api schema --check",
        "run phlo-api schema --apply",
        "run phlo-api schema --check",
    ]
    assert lock_is_free(project / ".phlo" / "upgrades" / engine.LOCK_NAME)


def test_migrate_metadata_does_nothing_when_current(project, world, stack, backups) -> None:
    ctx = _ctx(project, world, stack, backups, (METADATA,))
    stack.running.add("phlo-api")
    stack.oneoff_stdout[("schema", "--check")] = _schema_state("current")

    assert engine.migrate_metadata_schema(ctx)["state"] == "current"
    assert backups.created == []
    assert world.calls == []


OLD_FORMAT_CONFIG = "# my lakehouse\nname: lakehouse\nregulated_mode: false  # pilot\n"


def test_plan_reviews_the_phlo_yaml_rewrite_without_making_it(ctx, project, world) -> None:
    (project / "phlo.yaml").write_text(OLD_FORMAT_CONFIG)

    plan = plan_upgrade(ctx)

    assert plan.blockers == []
    assert (plan.config["from_version"], plan.config["to_version"]) == (1, 2)
    assert [step["name"] for step in plan.config["steps"]] == ["regulated_mode-to-regulated"]
    assert "+regulated: false  # pilot" in plan.config["diff"]
    review = next(call for call in world.calls if "upgrade" in call and "--dry-run" in call)
    assert "--read-older-config-format" in review
    assert (project / "phlo.yaml").read_text() == OLD_FORMAT_CONFIG


def test_a_phlo_yaml_the_rewrite_cannot_decide_blocks_the_plan(ctx, project) -> None:
    (project / "phlo.yaml").write_text("name: lakehouse\nregulated: true\nregulated_mode: false\n")

    plan = plan_upgrade(ctx)

    assert plan.config == {}
    assert any("regulated_mode and regulated disagree" in item for item in plan.blockers)
    with pytest.raises(UpgradeError, match="has blockers"):
        apply_upgrade(ctx, plan.token)


def test_apply_rewrites_phlo_yaml_after_packages_and_rollback_restores_it(
    ctx, project, world
) -> None:
    (project / "phlo.yaml").write_text(OLD_FORMAT_CONFIG)
    plan = plan_upgrade(ctx)
    world.calls.clear()
    world.fail["services start"] = CommandResult(1, "", "dagster image failed to build")

    with pytest.raises(UpgradeError, match="rolled back"):
        apply_upgrade(ctx, plan.token)

    keys = world.call_keys()
    assert keys[:4] == ["services stop", "uv sync", "migrate config", "services upgrade --dry-run"]
    assert (project / "phlo.yaml").read_text() == OLD_FORMAT_CONFIG

    world.fail.clear()
    assert apply_upgrade(ctx, plan.token).state == "applied"
    assert (project / "phlo.yaml").read_text() == (
        "# my lakehouse\nformat_version: 2\nname: lakehouse\nregulated: false  # pilot\n"
    )


PG_MAJOR = {"postgres": ("postgres:18.4-alpine3.24", "postgres:19.0-alpine3.24")}


def test_a_postgres_major_upgrade_is_planned_for_apply_to_do(ctx, world) -> None:
    world.stack_images = PG_MAJOR

    plan = plan_upgrade(ctx)

    assert plan.major_changes == {"postgres": {"from": 18, "to": 19}}
    assert plan.blockers == []
    reviews = [call for call in world.calls if world._key(call) == "services upgrade --dry-run"]
    assert all("--major-by-upgrade" in call for call in reviews)


def test_apply_moves_postgres_data_after_files_and_before_migrations(
    ctx, project, world, backups
) -> None:
    world.stack_images = PG_MAJOR
    plan = plan_upgrade(ctx)

    journal = apply_upgrade(ctx, plan.token)

    steps = [step["step"] for step in journal.steps]
    assert steps.index("files") < steps.index("reload-postgres") < steps.index("migrate")
    assert backups.replaced == [journal.backup_id]
    assert journal.reloading == ["postgres"]
    assert journal.reloads["postgres"]["to_version"] == "19.0"
    applies = [call for call in world.calls if world._key(call) == "services upgrade --apply"]
    assert all("--major-by-upgrade" in call for call in applies)


def test_a_failed_postgres_move_rolls_back_onto_a_fresh_data_volume(
    ctx, project, world, backups
) -> None:
    world.stack_images = PG_MAJOR
    plan = plan_upgrade(ctx)
    backups.fail_replace = True

    with pytest.raises(UpgradeError, match="rolled back"):
        apply_upgrade(ctx, plan.token)

    assert backups.fresh_restores == [True]
    assert load_journal(project, plan.token).state == "rolled_back"


def test_a_rollback_without_a_postgres_move_keeps_the_data_volume(ctx, world, backups) -> None:
    plan = plan_upgrade(ctx)
    world.fail["services start"] = CommandResult(1, "", "boom")

    with pytest.raises(UpgradeError, match="rolled back"):
        apply_upgrade(ctx, plan.token)

    assert plan.major_changes == {}
    assert backups.replaced == []
    assert backups.fresh_restores == [False]


def test_table_counts_follow_the_row_check_a_service_declares(monkeypatch, project) -> None:
    from phlo.plugins.discovery._service_definition import RowCheck

    check = RowCheck(("sqlcli", "-e"), "LIST", "COUNT {table}")
    monkeypatch.setattr(
        engine,
        "declared_upgrade_policies",
        lambda: {
            "warehouse": ServiceUpgradePolicy(row_check=check),
            "postgres": POLICIES["postgres"],
        },
    )
    asked: list[tuple[str, tuple[str, ...]]] = []

    def run(argv, **kwargs):
        asked.append(tuple(argv))
        return CommandResult(0, "main.events\n" if argv[-1] == "LIST" else "7\n", "")

    stack = engine.ComposeStack(project, run)
    monkeypatch.setattr(stack, "running_services", lambda: ("warehouse", "postgres"))
    monkeypatch.setattr(stack, "exec", lambda service, argv: run([service, *argv]))

    assert stack.table_counts() == {"main.events": 7}
    assert ("warehouse", "sqlcli", "-e", 'COUNT "main"."events"') in asked


def test_a_stack_without_a_row_check_has_nothing_to_count(monkeypatch, project) -> None:
    monkeypatch.setattr(engine, "declared_upgrade_policies", lambda: dict(POLICIES))
    stack = engine.ComposeStack(project, lambda argv, **kw: CommandResult(0, "", ""))
    monkeypatch.setattr(stack, "running_services", lambda: ("postgres",))

    assert stack.table_counts() is None


def test_a_journal_written_before_declared_reloads_still_loads(project) -> None:
    directory = project / ".phlo" / "upgrades" / "abc123"
    directory.mkdir(parents=True)
    (directory / "journal.json").write_text(
        json.dumps(
            {
                "token": "abc123",
                "state": "applied",
                "postgres_replaced": True,
                "postgres": {"to_version": "19.0"},
            }
        )
    )

    journal = load_journal(project, "abc123")

    assert journal is not None
    assert journal.reloading == ["postgres"]
    assert journal.reloads == {"postgres": {"to_version": "19.0"}}


def test_plan_blocks_an_upgrade_more_than_two_release_lines_ahead(ctx, project, world) -> None:
    (project / "uv.lock").write_text(_lock({"phlo": "0.17.0", "phlo-dagster": "0.17.0"}))
    plan = plan_upgrade(ctx)
    assert any("Upgrade to 0.19 first" in blocker for blocker in plan.blockers)
    assert plan.untested_path is None
    with pytest.raises(UpgradeError, match="blockers"):
        apply_upgrade(ctx, plan.token)


def test_allow_untested_path_records_the_choice_instead_of_blocking(ctx, project, world) -> None:
    (project / "uv.lock").write_text(_lock({"phlo": "0.17.0", "phlo-dagster": "0.17.0"}))
    plan = plan_upgrade(ctx, allow_untested_path=True)
    assert plan.blockers == []
    assert plan.untested_path is not None and "0.17.0" in plan.untested_path


def test_two_release_lines_ahead_is_a_tested_path(ctx, project, world) -> None:
    (project / "uv.lock").write_text(_lock({"phlo": "0.18.2", "phlo-dagster": "0.18.2"}))
    plan = plan_upgrade(ctx)
    assert plan.blockers == [] and plan.untested_path is None


def test_a_project_without_a_generation_record_is_reviewed_against_its_release(
    ctx, project, world
) -> None:
    """Verify a pre-0.19 project's unedited files are not mistaken for operator edits."""
    (project / ".phlo" / "upgrade-baseline.json").unlink()
    plan = plan_upgrade(ctx)

    init = next(call for call in world.calls if world._key(call) == "services init")
    assert init[:6] == ("uv", "run", "--frozen", "--no-sync", "--project", str(project))
    review = next(c for c in world.calls if world._key(c) == "services upgrade --dry-run")
    rendered = Path(review[review.index("--previous-generated") + 1])
    assert rendered.name == "previous-generated"
    kept = project / ".phlo" / "upgrades" / plan.token / "previous-generated"
    assert (kept / "phlo.yaml").read_text() == (project / "phlo.yaml").read_text()

    apply_upgrade(ctx, plan.token)
    for key in ("services upgrade --dry-run", "services upgrade --apply"):
        call = [c for c in world.calls if world._key(c) == key][-1]
        assert call[call.index("--previous-generated") + 1] == str(kept)


def test_a_project_with_a_generation_record_is_not_rendered_again(ctx, world) -> None:
    plan_upgrade(ctx)
    assert "services init" not in world.call_keys()
    review = next(c for c in world.calls if world._key(c) == "services upgrade --dry-run")
    assert "--previous-generated" not in review


def test_each_file_is_reviewed_against_the_render_that_produced_it(
    ctx, project, world, monkeypatch
) -> None:
    """Verify a release that rendered in hash order is matched by one of its seeds."""
    (project / ".phlo" / "upgrade-baseline.json").unlink()
    seeds: list[str] = []
    inner = world.__call__

    def run(argv, *, cwd, timeout=None):
        if "init" in argv:
            seed = Path(argv[argv.index("--env-file") + 1]).read_text().strip()
            seeds.append(seed)
            compose = COMPOSE_OLD if seed == "PYTHONHASHSEED=2" else "other\n"
            (cwd / ".phlo").mkdir()
            (cwd / ".phlo" / "docker-compose.yml").write_text(compose)
        return inner(argv, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(ctx, "run", run)
    plan = plan_upgrade(ctx)

    assert seeds == ["PYTHONHASHSEED=0", "PYTHONHASHSEED=1", "PYTHONHASHSEED=2"]
    kept = project / ".phlo" / "upgrades" / plan.token / "previous-generated"
    assert (kept / ".phlo" / "docker-compose.yml").read_text() == COMPOSE_OLD
    assert not list(kept.glob("render-*"))


def test_a_recorded_provider_rewrite_still_matches_its_render(
    ctx, project, world, monkeypatch
) -> None:
    """Verify a compose file a provider command rewrote is reviewed against its source render."""
    (project / ".phlo" / "upgrade-baseline.json").unlink()
    compose = project / ".phlo" / "docker-compose.yml"
    rewritten = COMPOSE_OLD + "  minio:\n    image: phlo-minio\n"
    compose.write_text(rewritten)
    (project / ".phlo" / "upgrade-rewrites.json").write_text(
        json.dumps(
            {
                "rewrites": [
                    {
                        "path": ".phlo/docker-compose.yml",
                        "from": digest(COMPOSE_OLD.encode()),
                        "to": digest(rewritten.encode()),
                        "by": "phlo minio migrate-image",
                    }
                ]
            }
        )
    )
    seeds: list[str] = []
    inner = world.__call__

    def run(argv, *, cwd, timeout=None):
        if "init" in argv:
            seed = Path(argv[argv.index("--env-file") + 1]).read_text().strip()
            seeds.append(seed)
            (cwd / ".phlo").mkdir()
            (cwd / ".phlo" / "docker-compose.yml").write_text(
                COMPOSE_OLD if seed == "PYTHONHASHSEED=1" else "other\n"
            )
        return inner(argv, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(ctx, "run", run)
    plan = plan_upgrade(ctx)

    assert seeds == ["PYTHONHASHSEED=0", "PYTHONHASHSEED=1"]
    kept = project / ".phlo" / "upgrades" / plan.token / "previous-generated"
    assert (kept / ".phlo" / "docker-compose.yml").read_text() == COMPOSE_OLD


def test_a_migration_container_gets_the_new_release_writable_binds(monkeypatch, project) -> None:
    """A release can bind a directory the old one never created; the one-off run makes it."""
    stack = engine.ComposeStack(project, lambda argv, **kw: CommandResult(0, "", ""))
    monkeypatch.setattr(stack, "_compose", lambda profiles, *args: list(args))
    assert not (project / ".phlo/uploads").exists()

    assert stack.run_oneoff("phlo-api", ["phlo-api", "migrate"], ()).returncode == 0

    assert (project / ".phlo/uploads").is_dir()


def test_a_service_that_was_down_before_does_not_undo_the_upgrade(ctx, project, stack) -> None:
    stack.running.add("superset")
    stack.running_before.add("superset")
    plan = plan_upgrade(ctx)
    stack.unhealthy = ["superset"]
    assert apply_upgrade(ctx, plan.token).broken_before == ["superset"]
    assert load_journal(project, plan.token).state == "applied"


NOT_READY = CommandResult(
    1,
    "Starting...\n",
    " Container trino Started\nError: services did not become ready within 60s: x (state=restarting)."
    "\n\nRun: phlo services list\n",
)


def test_a_service_that_was_down_before_may_stay_down(ctx, project, stack, world) -> None:
    """`phlo services start` fails on it, though everything else runs."""
    ctx.get_migrations = list
    plan = plan_upgrade(ctx)
    stack.unhealthy = ["superset"]  # It keeps stopping, so it does not count as running.
    world.fail["services start"] = NOT_READY

    assert apply_upgrade(ctx, plan.token).state == "applied"

    world.fail["services start"] = NOT_READY
    assert rollback_upgrade(ctx, plan.token, confirm=plan.token).state == "rolled_back"


def test_going_back_names_a_service_that_stays_down(ctx, project, stack, world) -> None:
    """The files and the data are back, so going back did work."""
    ctx.get_migrations = list
    plan = plan_upgrade(ctx)
    apply_upgrade(ctx, plan.token)
    stack.unhealthy = ["trino"]
    world.fail["services start"] = NOT_READY

    journal = rollback_upgrade(ctx, plan.token, confirm=plan.token)

    assert (journal.state, journal.error) == ("rolled_back", None)
    assert journal.left_down() == "Everything is back, but trino did not start."
    assert load_journal(project, plan.token).not_started == ["trino"]


def test_going_back_fails_when_nothing_starts(ctx, project, stack, world) -> None:
    ctx.get_migrations = list
    plan = plan_upgrade(ctx)
    apply_upgrade(ctx, plan.token)
    stack.unhealthy = ["dagster", "postgres", "trino"]
    world.fail["services start"] = NOT_READY
    with pytest.raises(UpgradeError):
        rollback_upgrade(ctx, plan.token, confirm=plan.token)
    assert load_journal(project, plan.token).error.startswith("rollback: ")

    stack.unhealthy = []
    assert rollback_upgrade(ctx, plan.token, confirm=plan.token).error is None


def test_a_failed_start_says_which_service_and_its_last_words(ctx, project, stack, world) -> None:
    ctx.get_migrations = list
    plan = plan_upgrade(ctx)
    stack.logs = {"trino": ["cannot read the new settings"]}

    # Before the upgrade, right after the failed start, and after going back.
    answers = iter([[], ["trino"], []])
    stack.wait_healthy = lambda services, timeout: next(answers)
    world.fail["services start"] = NOT_READY
    with pytest.raises(UpgradeError):
        apply_upgrade(ctx, plan.token)

    assert load_journal(project, plan.token).error == (
        "trino did not start. The last lines of its log:\ncannot read the new settings"
    )


@pytest.mark.parametrize(
    ("states", "can_go_back"),
    [
        (["applied", "applied"], [False, True]),
        (["applied", "rolled_back"], [True, False]),
        (["rollback_failed", "rolled_back"], [False, False]),
        (["applied", "failed"], [False, True]),
        (["rollback_failed", "planned"], [True, False]),
    ],
)
def test_only_the_last_upgrade_in_place_can_be_undone(project, states, can_go_back) -> None:
    history = [{"token": f"{number}", "state": state} for number, state in enumerate(states)]
    past = _past(project, history)
    assert [upgrade["can_go_back"] for upgrade in reversed(past)] == can_go_back


def _overview(project, stack) -> dict:
    return overview(project, stack=stack)


def test_the_overview_shows_the_open_plan_until_the_project_changes(ctx, project, stack) -> None:
    assert _overview(project, stack)["release"] == "0.19.0"
    assert _overview(project, stack)["plan"] is None
    note_newest(project, "0.20.0")
    token = plan_upgrade(ctx).token
    stack.unhealthy = ["trino"]

    seen = _overview(project, stack)
    assert seen["looked"]["newest"] == "0.20.0"
    plan = seen["plan"]
    assert (plan["token"], plan["from"], plan["to"]) == (token, "0.19.0", "0.20.0")
    assert {"name": "phlo", "before": "0.19.0", "after": "0.20.0"} in plan["packages"]
    assert plan["images"] == [
        {"name": "dagster", "before": "phlo-dagster:0.19.0", "after": "phlo-dagster:0.20.0"}
    ]
    assert plan["not_answering"] == ["trino"]
    assert "content" not in json.dumps(plan["files"])

    (project / "phlo.yaml").write_text("name: other\n", encoding="utf-8")
    assert _overview(project, stack)["plan"] is None


def test_the_overview_says_how_an_upgrade_went(ctx, project, world, stack) -> None:
    token = plan_upgrade(ctx).token
    world.fail["services start"] = CommandResult(1, "", "dagster image failed to build")
    with pytest.raises(UpgradeError):
        apply_upgrade(ctx, token)
    seen = _overview(project, stack)
    assert seen["plan"] is None
    [upgrade] = seen["upgrades"]
    assert upgrade["state"] == "rolled_back" and not upgrade["can_go_back"]
    assert "failed to build" in upgrade["error"] and upgrade["tables_checked"] == 1

    apply_upgrade(ctx, token)
    [upgrade] = _overview(project, stack)["upgrades"]
    assert upgrade["can_go_back"] and upgrade["error"] is None


def test_the_overview_says_why_a_project_cannot_be_upgraded(project, stack) -> None:
    (project / "uv.lock").unlink()
    assert "uv sync" in _overview(project, stack)["not_possible"]


def test_a_failed_image_build_says_what_the_failed_step_said():
    said = """#5 [2/3] RUN install foo
#5 0.171 looking for foo
#5 ERROR: process "/bin/sh -c install foo" did not complete successfully: exit code: 3
------
 > [2/3] RUN install foo:
0.171 looking for foo
0.171 no such package: foo
------
Dockerfile:2
--------------------
   1 |     FROM base
   2 | >>> RUN install foo
--------------------
ERROR: failed to build: failed to solve: process "/bin/sh -c install foo" did not complete
"""
    assert CommandResult(1, "", said).tail() == "looking for foo\nno such package: foo"


def test_a_build_that_ends_in_another_way_shows_its_last_lines():
    said = "STEP 2/3: RUN install foo\nno such package: foo\nError: building at STEP 2/3: exit 3\n"
    assert CommandResult(1, "", said).tail() == said.strip()


def test_a_project_without_containers_is_told_what_to_run(project, stack) -> None:
    (project / "phlo.yaml").write_text(
        "name: shop\ninfrastructure:\n  container_backend: none\n", encoding="utf-8"
    )
    seen = _overview(project, stack)
    assert "without containers" in seen["not_possible"]
    assert seen["command"] == "phlo upgrade packages"
    assert seen["plan"] is None


def test_no_scheduled_run_starts_between_the_backup_and_the_new_release(
    ctx, stack, backups
) -> None:
    stack.running |= {"dagster-daemon"}
    stack.running_before |= {"dagster-daemon"}
    ctx.run_starters = ("dagster-daemon",)
    plan = plan_upgrade(ctx)

    backups.fail_create = True
    with pytest.raises(UpgradeError, match="nothing was changed"):
        apply_upgrade(ctx, plan.token)
    assert stack.events == ["stop dagster-daemon", "start dagster-daemon"]

    backups.fail_create = False
    stack.events.clear()
    journal = apply_upgrade(ctx, plan.token)
    assert stack.events[0] == "stop dagster-daemon"
    assert "dagster-daemon" in journal.running_services


def test_an_upgrade_that_ends_right_after_its_backup_starts_what_that_stopped(
    ctx, stack, backups, monkeypatch
) -> None:
    plan = plan_upgrade(ctx)
    make = backups.create

    def leaves_them_stopped(root: Path, reason: str) -> str:
        stack.running.clear()
        return make(root, reason)

    def ended() -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(backups, "create", leaves_them_stopped)
    monkeypatch.setattr(engine.steps, "no_way_back", ended)
    with pytest.raises(UpgradeError, match="nothing was changed"):
        apply_upgrade(ctx, plan.token)
    assert stack.events == ["start dagster,postgres,trino"]


def test_rows_loaded_while_the_services_start_do_not_undo_the_upgrade(ctx, stack, backups) -> None:
    plan = plan_upgrade(ctx)
    stack.counts_after = [{"raw.events": 2}, {"raw.events": 5}]
    assert apply_upgrade(ctx, plan.token).state == "applied"
    assert backups.restored == []


def test_a_store_that_does_not_come_up_runs_no_migration(
    project, world, stack, backups, migrations
) -> None:
    ctx = _ctx(project, world, stack, backups, migrations)
    plan = plan_upgrade(ctx)
    needed = [name for migration in migrations for name in migration.requires]
    assert needed == ["postgres"] * len(needed) and needed
    world.stack.unhealthy = ["postgres"]
    with pytest.raises(UpgradeError, match="stores needed for migrations did not become healthy"):
        apply_upgrade(ctx, plan.token)
    assert not [event for event in stack.events if event.startswith("run ")]


def test_rows_that_cannot_be_counted_afterwards_are_not_taken_for_kept(ctx, stack) -> None:
    plan = plan_upgrade(ctx)
    stack.counts_after = [{"raw.events": 2}, None, {"raw.events": 2}]
    with pytest.raises(UpgradeError, match="could not count table rows after the upgrade"):
        apply_upgrade(ctx, plan.token)
    assert load_journal(ctx.root, plan.token).state == "rolled_back"


def test_a_failed_backup_is_named_though_scheduled_runs_do_not_start_again(
    project, world, stack, backups, migrations, monkeypatch
) -> None:
    ctx = _ctx(project, world, stack, backups, migrations)
    ctx.run_starters = ("dagster",)
    plan = plan_upgrade(ctx)
    backups.fail_create = True

    def refuse(services, profiles) -> None:
        raise UpgradeError("could not start dagster")

    monkeypatch.setattr(stack, "start_services", refuse)
    with pytest.raises(UpgradeError) as failed:
        apply_upgrade(ctx, plan.token)
    assert "disk full" in str(failed.value)
    assert "could not start dagster" in str(failed.value)


@pytest.fixture
def pending(project, world, stack, backups) -> UpgradeContext:
    """A stack in place whose metadata schema is one step behind."""
    stack.running.add("phlo-api")
    stack.running_before.add("phlo-api")
    stack.oneoff[("schema", "--check")] = [1, 1, 0]
    stack.oneoff_stdout[("schema", "--check")] = _schema_state("pending")
    return _ctx(project, world, stack, backups, (METADATA,))


@pytest.mark.parametrize(("code", "said"), [(2, None), (0, "nothing"), (1, "")])
def test_a_schema_check_that_says_nothing_is_not_taken_for_current(
    pending, stack, backups, code, said
) -> None:
    stack.oneoff[("schema", "--check")] = [code]
    if said is not None:
        stack.oneoff_stdout[("schema", "--check")] = said
    with pytest.raises(UpgradeError, match="checking the metadata schema in phlo-api failed"):
        engine.migrate_metadata_schema(pending)
    assert backups.created == []


def test_the_schema_is_not_read_from_a_store_that_is_down(pending, stack) -> None:
    stack.unhealthy = ["postgres"]
    with pytest.raises(UpgradeError, match="did not become healthy: postgres"):
        engine.metadata_schema_status(pending)
    assert stack.events == []


def test_a_metadata_migration_that_failed_leaves_the_stack_stopped(
    pending, stack, world, backups
) -> None:
    stack.oneoff[("schema", "--apply")] = [1]
    with pytest.raises(UpgradeError, match="migration phlo-api.metadata-schema failed") as failed:
        engine.migrate_metadata_schema(pending)
    assert "The stack was left stopped" in failed.value.hint
    # Only postgres was started, for the migration.
    assert [call[-2:] for call in world.calls if "start" in call] == [("--service", "postgres")]


def test_a_service_that_stays_down_after_a_metadata_migration_is_named(
    pending, stack, monkeypatch
) -> None:
    waits: list[list[str]] = []

    def wait(services, timeout):
        waits.append(list(services))
        return ["phlo-api"] if len(waits) == 3 else []

    monkeypatch.setattr(stack, "wait_healthy", wait)
    with pytest.raises(UpgradeError, match="after the migration: phlo-api") as failed:
        engine.migrate_metadata_schema(pending)
    assert "20261202T000000Z-abcdef" in failed.value.hint
    assert waits[2] == ["dagster", "phlo-api", "postgres", "trino"]


def test_a_stopped_stack_is_stopped_again_after_a_metadata_migration(project, backups) -> None:
    (project / ".phlo/docker-compose.yml").write_text("services:\n  phlo-api: {}\n  postgres: {}\n")
    stack = FakeStack(running=())
    stack.running_before = {"postgres"}
    stack.oneoff[("schema", "--check")] = [1, 1, 0]
    stack.oneoff_stdout[("schema", "--check")] = _schema_state("pending")
    world = FakeWorld(project, stack)
    ctx = _ctx(project, world, stack, backups, (METADATA,))
    assert engine.migrate_metadata_schema(ctx)["state"] == "applied"
    assert stack.running == set()
    assert world.call_keys()[-1] == "services stop"


def _keep_code_as_before_domains(project: Path) -> dict[str, str]:
    files = {
        "workflows/__init__.py": "",
        "workflows/schemas/shop.py": "class Orders:\n    pass\n",
        "workflows/ingestion/shop/orders.py": "from workflows.schemas.shop import Orders\n",
        "transforms/gold/daily_sales.sql": "select 1 as one\n",
        "README.md": "Load it with `phlo materialize dlt_orders`.\n",
    }
    for name, text in files.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text)
    return files


def _code_in(project: Path) -> dict[str, str]:
    return {
        path.relative_to(project).as_posix(): path.read_text()
        for path in project.rglob("*")
        if path.suffix in {".py", ".sql", ".md"} and ".phlo" not in path.parts
    }


def test_an_upgrade_moves_the_code_into_domains_and_a_rollback_moves_it_back(
    ctx, project, world
) -> None:
    before = _keep_code_as_before_domains(project)
    plan = plan_upgrade(ctx)
    assert _code_in(project) == before
    moved_to = plan.domains["moves"]["workflows/ingestion/shop/orders.py"]
    assert moved_to == "domains/shop/ingest/orders.py"
    assert "README.md" in plan.domains["changed"]

    apply_upgrade(ctx, plan.token)

    after = _code_in(project)
    assert after[moved_to] == "from domains.shop.schemas import Orders\n"
    assert after["README.md"] == "Load it with `phlo run dlt_orders`.\n"
    assert not (project / "workflows").exists()

    rollback_upgrade(ctx, plan.token, confirm=plan.token)

    assert _code_in(project) == before
    assert not (project / "domains").exists()


def test_code_that_changed_since_the_plan_is_not_moved(ctx, project) -> None:
    _keep_code_as_before_domains(project)
    plan = plan_upgrade(ctx)
    (project / "workflows/ingestion/shop/items.py").write_text("ITEMS = 1\n")
    before = _code_in(project)

    with pytest.raises(UpgradeError, match="files changed since the plan"):
        apply_upgrade(ctx, plan.token)

    assert _code_in(project) == before


def test_a_project_that_can_not_be_moved_blocks_the_plan(ctx, project) -> None:
    _keep_code_as_before_domains(project)
    taken = project / "domains/shop/ingest/orders.py"
    taken.parent.mkdir(parents=True)
    taken.write_text("OTHER = 1\n")

    plan = plan_upgrade(ctx)

    assert any("a folder for each domain" in blocker for blocker in plan.blockers)
