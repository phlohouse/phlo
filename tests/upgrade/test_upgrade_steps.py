"""All that an upgrade, a way back and a metadata migration do, step by step and in order.

The tools and the stack are the ones in memory of ``test_upgrade_engine``. Here they also
write down each command with its folder and time limit, between the messages someone reads.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
from datetime import datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo.infrastructure import container_backend
from phlo.plugins.discovery._service_definition import ServiceUpgradePolicy
from phlo.upgrade import engine
from phlo.upgrade.engine import (
    CommandResult,
    UpgradeContext,
    UpgradeError,
    apply_upgrade,
    load_plan,
    plan_upgrade,
    rollback_upgrade,
)
from phlo.upgrade.migrations import DataReload, UpgradeMigration
from tests.upgrade.test_upgrade_engine import (
    ADOPTIONS,
    COMPOSE_OLD,
    NEW,
    OLD,
    FakeBackups,
    FakeStack,
    FakeWorld,
    _lock,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

_API = UpgradeMigration(
    id="api.004",
    service="phlo-api",
    description="api schema",
    check=("check",),
    apply=("apply",),
)
_DAGSTER = UpgradeMigration(
    id="dagster.instance",
    service="dagster",
    description="dagster storage",
    apply=("dagster", "instance", "migrate"),
    requires=("postgres", "minio"),
)
_SCHEMA = UpgradeMigration(
    id="api.metadata-schema",
    service="phlo-api",
    description="metadata schema",
    check=("schema", "--check"),
    apply=("schema", "--apply"),
)
_FAILED = CommandResult(1, "", "Error: it is broken")


class Stack(FakeStack):
    said: list[str]

    def _note(self, text: str) -> None:
        self.said.append(f"  stack: {text}")

    def stop_all(self) -> None:
        self._note("stop every container")
        super().stop_all()

    def wait_healthy(self, services: Sequence[str], timeout: float) -> list[str]:
        self._note(f"wait up to {timeout:.0f} s for {', '.join(services) or 'nothing'}")
        return super().wait_healthy(services, timeout)

    def run_oneoff(
        self, service: str, argv: Sequence[str], profiles: Sequence[str]
    ) -> CommandResult:
        self._note(f"run {' '.join(argv)} in {service}, profiles {list(profiles)}")
        return super().run_oneoff(service, argv, profiles)

    def stop_services(self, services: Sequence[str], profiles: Sequence[str]) -> None:
        self._note(f"stop {', '.join(services)}, profiles {list(profiles)}")

    def start_services(self, services: Sequence[str], profiles: Sequence[str]) -> None:
        self._note(f"start {', '.join(services)}, profiles {list(profiles)}")

    def adopt(self, adoption: Any) -> bool:
        self._note(f"adopt {adoption.id}")
        return super().adopt(adoption)

    def table_counts(self) -> dict[str, int] | None:
        self._note("count rows")
        return super().table_counts()


class Backups(FakeBackups):
    said: list[str]

    def create(self, root: Path, reason: str) -> str:
        self.said.append(f"  backup: {reason}")
        return super().create(root, reason)

    def restore(self, root: Path, backup_id: str, *, options: Any = None) -> None:
        self.said.append(f"  restore {backup_id}, options {options}")
        super().restore(root, backup_id, options=options)

    def steps(self, *, running: bool) -> list[str]:
        return ["Copy the databases", "Start the services"] if running else ["Copy the databases"]

    def reload(self, root: Path, backup_id: str, reload: DataReload) -> dict:
        self.said.append(f"  reload {reload.service} from {backup_id}")
        return super().reload(root, backup_id, reload)


class Lakehouse:
    """A project on 0.19.0 whose tools, stack and backups write down what they are asked."""

    def __init__(self, folder: Path, running: Sequence[str]) -> None:
        self.root = folder / "lakehouse"
        (self.root / ".phlo").mkdir(parents=True)
        (self.root / "phlo.yaml").write_text("format_version: 2\nname: lakehouse\n")
        (self.root / "pyproject.toml").write_text('[project]\nname = "lakehouse"\n')
        (self.root / "uv.lock").write_text(_lock(OLD))
        (self.root / ".phlo" / "docker-compose.yml").write_text(COMPOSE_OLD)
        (self.root / ".phlo" / "upgrade-baseline.json").write_text('{"files": {}}')
        self.said: list[str] = []
        self.stack = Stack(running)
        self.stack.said = self.said
        self.backups = Backups()
        self.backups.said = self.said
        self.world = FakeWorld(self.root, self.stack)
        self.migrations: tuple[UpgradeMigration, ...] = (_API, _DAGSTER)
        self.run_starters: tuple[str, ...] = ()

    def run(self, argv: Sequence[str], *, cwd: Path, timeout: float | None = None) -> CommandResult:
        limit = f", at most {timeout} s" if timeout else ""
        self.said.append(f"  $ {' '.join(argv)}  (in {cwd}{limit})")
        return self.world(argv, cwd=cwd, timeout=timeout)

    def context(self) -> UpgradeContext:
        return UpgradeContext(
            root=self.root,
            run=self.run,
            stack=self.stack,
            backups=self.backups,
            migrations=self.migrations,
            adoptions=ADOPTIONS,
            run_starters=self.run_starters,
            policies={
                "postgres": ServiceUpgradePolicy(
                    retain_storage=True,
                    image_change="same-major",
                    label="PostgreSQL",
                    major_change="reload-from-backup",
                )
            },
            reloads={
                "postgres": DataReload(
                    service="postgres",
                    reload=lambda root, backup_id, progress: {},
                    restore_options={"fresh_postgres": True},
                )
            },
            prefix="/opt/uv-tools/phlo",
            installed=NEW.get,
            uv="uv",
            python="python",
            report=self.said.append,
        )

    def planned(self) -> str:
        """Plan an upgrade, forget what that said, and give its token."""
        token = plan_upgrade(self.context()).token
        self.said.clear()
        return token


def told(lakehouse: Lakehouse, *more: str) -> str:
    text = "\n".join([*lakehouse.said, *more]) + "\n"
    text = text.replace(str(lakehouse.root), "ROOT")
    text = re.sub(r"staging-[0-9a-f]{12}", "staging-ID", text)
    text = re.sub(r"\b[0-9a-f]{64}\b", "SHA", text)
    text = re.sub(r"\b[0-9a-f]{16}\b", "TOKEN", text)
    return re.sub(r"\d{4}-\d\d-\d\dT[0-9:]{8}\+00:00", "NOW", text)


def saved(lakehouse: Lakehouse, token: str, name: str) -> str:
    return (lakehouse.root / ".phlo" / "upgrades" / token / name).read_text()


def record(lakehouse: Lakehouse, token: str) -> str:
    """The journal, with its steps on one line."""
    journal = json.loads(saved(lakehouse, token, "journal.json"))
    assert all(datetime.fromisoformat(step["at"]).tzinfo for step in journal["steps"])
    journal["steps"] = " ".join(step["step"] for step in journal["steps"])
    return "\n".join(f"{name}: {json.dumps(value)}" for name, value in journal.items())


def refused(step: Callable[[], object]) -> str:
    """What the error of a step says, with its hint."""
    with pytest.raises(UpgradeError) as caught:
        step()
    hint = f"\nhint: {caught.value.hint}" if caught.value.hint else ""
    return f"{type(caught.value).__name__}: {caught.value}{hint}"


RUNNING = ("dagster", "minio", "phlo-api", "postgres")


@pytest.fixture
def lakehouse(tmp_path: Path) -> Lakehouse:
    return Lakehouse(tmp_path, RUNNING)


def test_a_plan(lakehouse: Lakehouse) -> None:
    token = plan_upgrade(lakehouse.context(), to="0.20.0").token
    assert (
        told(lakehouse, saved(lakehouse, token, "plan.json").rstrip())
        == """\
Resolving phlo 0.20.0 for this project
  $ uv lock --upgrade-package phlo==0.20.0 --upgrade-package phlo-dagster  (in ROOT/.phlo/upgrades/staging-ID/project, at most 900 s)
Reviewing generated service files against the new release
  $ python -m phlo services upgrade --dry-run --major-by-upgrade --output ROOT/.phlo/upgrades/staging-ID/stack-plan.json  (in ROOT)
{
  "blockers": [],
  "candidate_lock_sha256": "SHA",
  "config": {},
  "created_at": "NOW",
  "current": {
    "phlo": "0.19.0",
    "phlo-dagster": "0.19.0"
  },
  "images": {
    "dagster": [
      "phlo-dagster:0.19.0",
      "phlo-dagster:0.20.0"
    ]
  },
  "inputs": {
    "phlo.yaml": "SHA",
    "pyproject.toml": "SHA",
    "uv.lock": "SHA"
  },
  "major_changes": {},
  "migrations": [
    "api.004",
    "dagster.instance"
  ],
  "profiles": [
    "api"
  ],
  "project_root": "ROOT",
  "running_services": [
    "dagster",
    "minio",
    "phlo-api",
    "postgres"
  ],
  "schema_version": 4,
  "stack_changes": [
    {
      "after": "SHA",
      "before": "SHA",
      "mode": 420,
      "path": ".phlo/docker-compose.yml",
      "state": "replace"
    }
  ],
  "stack_token": "SHA",
  "target": {
    "phlo": "0.20.0",
    "phlo-dagster": "0.20.0"
  },
  "token": "TOKEN",
  "untested_path": null
}
"""
    )


def test_a_plan_with_all_that_can_stand_in_its_way(lakehouse: Lakehouse) -> None:
    root = lakehouse.root
    (root / "phlo.yaml").write_text("name: lakehouse\nregulated_mode: false\n")
    (root / ".phlo" / "upgrade-baseline.json").unlink()
    (root / "uv.lock").write_text(_lock({"phlo": "0.16.0", "phlo-dagster": "0.16.0"}))
    lakehouse.world.stack_conflict = True
    lakehouse.world.stack_migrations = ("trino: its image changes in an unknown way",)
    lakehouse.world.stack_images = {"postgres": ("postgres:18.1", "postgres:19.0")}
    token = plan_upgrade(lakehouse.context()).token
    assert (
        told(lakehouse, saved(lakehouse, token, "plan.json").rstrip())
        == """\
Resolving the latest phlo for this project
  $ uv lock --upgrade-package phlo --upgrade-package phlo-dagster  (in ROOT/.phlo/upgrades/staging-ID/project, at most 900 s)
phlo.yaml will be rewritten from format 1 to 2
Reviewing generated service files against the new release
  $ uv run --frozen --no-sync --project ROOT --env-file ROOT/.phlo/upgrades/staging-ID/previous-generated/render-0/seed.env phlo services init  (in ROOT/.phlo/upgrades/staging-ID/previous-generated/render-0, at most 900 s)
  $ python -m phlo services upgrade --dry-run --major-by-upgrade --read-older-config-format --previous-generated ROOT/.phlo/upgrades/staging-ID/previous-generated --output ROOT/.phlo/upgrades/staging-ID/stack-plan.json  (in ROOT)
{
  "blockers": [
    ".phlo/docker-compose.yml: edited since it was generated; move the edit into phlo.yaml or .phlo/overrides/compose.yaml, then plan again",
    "trino: its image changes in an unknown way",
    "phlo 0.20.0 is 4 releases ahead of 0.16.0, and a release is only tested upgrading from the 2 release lines before it. Upgrade to 0.18 first (`phlo upgrade plan --to '0.18.*'`), then plan again, or pass --allow-untested-path to go straight there."
  ],
  "candidate_lock_sha256": "SHA",
  "config": {
    "changes": [
      {
        "after": "format_version: 2\\nname: lakehouse\\nregulated: false\\n",
        "before": "name: lakehouse\\nregulated_mode: false\\n",
        "path": "phlo.yaml"
      }
    ],
    "diff": "--- phlo.yaml\\n+++ phlo.yaml (migrated)\\n@@ -1,2 +1,3 @@\\n+format_version: 2\\n name: lakehouse\\n-regulated_mode: false\\n+regulated: false\\n",
    "from_version": 1,
    "new_sha256": "SHA",
    "steps": [
      {
        "name": "regulated_mode-to-regulated",
        "summary": "rename the removed regulated_mode key to regulated",
        "version": 2
      }
    ],
    "to_version": 2
  },
  "created_at": "NOW",
  "current": {
    "phlo": "0.16.0",
    "phlo-dagster": "0.16.0"
  },
  "images": {
    "dagster": [
      "phlo-dagster:0.19.0",
      "phlo-dagster:0.20.0"
    ],
    "postgres": [
      "postgres:18.1",
      "postgres:19.0"
    ]
  },
  "inputs": {
    "phlo.yaml": "SHA",
    "pyproject.toml": "SHA",
    "uv.lock": "SHA"
  },
  "major_changes": {
    "postgres": {
      "from": 18,
      "to": 19
    }
  },
  "migrations": [
    "api.004",
    "dagster.instance"
  ],
  "profiles": [
    "api"
  ],
  "project_root": "ROOT",
  "running_services": [
    "dagster",
    "minio",
    "phlo-api",
    "postgres"
  ],
  "schema_version": 4,
  "stack_changes": [
    {
      "after": "SHA",
      "before": "SHA",
      "mode": 420,
      "path": ".phlo/docker-compose.yml",
      "state": "conflict"
    }
  ],
  "stack_token": "SHA",
  "target": {
    "phlo": "0.20.0",
    "phlo-dagster": "0.20.0"
  },
  "token": "TOKEN",
  "untested_path": null
}
"""
    )


def test_an_upgrade(lakehouse: Lakehouse) -> None:
    lakehouse.run_starters = ("dagster-daemon", "dagster")
    lakehouse.stack.adoptable = {"catalog.data"}
    lakehouse.stack.oneoff[("check",)] = [1, 0]
    token = lakehouse.planned()
    journal = apply_upgrade(lakehouse.context(), token)
    assert journal.state == "applied"
    assert (
        told(lakehouse, record(lakehouse, token))
        == """\
  stack: wait up to 0 s for dagster, minio, phlo-api, postgres
Holding scheduled runs until the upgrade is done
  stack: stop dagster, profiles ['api']
Counting table rows before the upgrade
  stack: count rows
Backing up the lakehouse
  backup: before upgrade 0.19.0 -> 0.20.0
  stack: adopt catalog.data
Moved the catalogue onto the catalog-data volume
Stopping the phlo 0.19.0 stack
  $ uv run --frozen --no-sync phlo services stop --profile api  (in ROOT, at most 600 s)
Installing phlo 0.20.0 into the project
  $ uv sync --frozen  (in ROOT, at most 1800 s)
Updating generated service files
  $ uv run --frozen --no-sync phlo services upgrade --dry-run --major-by-upgrade --output ROOT/.phlo/upgrades/TOKEN/stack-apply.json  (in ROOT)
  $ uv run --frozen --no-sync phlo services upgrade --apply ROOT/.phlo/upgrades/TOKEN/stack-apply.json --confirm SHA --major-by-upgrade  (in ROOT)
Running data migrations
  $ uv run --frozen --no-sync phlo services start --service postgres,minio  (in ROOT, at most 1800 s)
  stack: wait up to 600 s for postgres, minio
  stack: run check in phlo-api, profiles ['api']
Applying migration api.004: api schema
  stack: run apply in phlo-api, profiles ['api']
  stack: run check in phlo-api, profiles ['api']
Applying migration dagster.instance: dagster storage
  stack: run dagster instance migrate in dagster, profiles ['api']
Starting the phlo 0.20.0 stack
  $ uv run --frozen --no-sync phlo services start  (in ROOT, at most 3600 s)
  $ uv run --frozen --no-sync phlo services start --profile api  (in ROOT, at most 3600 s)
Checking services and data
  stack: wait up to 600 s for dagster, minio, phlo-api, postgres
  stack: count rows
backup_id: "20261202T000000Z-abcdef"
error: null
migrations: [{"id": "api.004", "outcome": "applied"}, {"id": "dagster.instance", "outcome": "applied"}]
profiles: ["api"]
reloading: []
reloads: {}
running_services: ["dagster", "minio", "phlo-api", "postgres"]
state: "applied"
steps: "hold check backup stop packages files migrate start verify"
table_counts: {"raw.events": 2}
token: "TOKEN"
"""
    )


def test_an_upgrade_that_rewrites_settings_and_moves_a_database(lakehouse: Lakehouse) -> None:
    root = lakehouse.root
    (root / "phlo.yaml").write_text("name: lakehouse\nregulated_mode: false\n")
    (root / ".phlo" / "upgrade-baseline.json").unlink()
    lakehouse.world.stack_images = {"postgres": ("postgres:18.1", "postgres:19.0")}
    lakehouse.migrations = ()
    token = lakehouse.planned()
    apply_upgrade(lakehouse.context(), token)
    assert (
        told(lakehouse, record(lakehouse, token))
        == """\
  stack: wait up to 0 s for dagster, minio, phlo-api, postgres
Counting table rows before the upgrade
  stack: count rows
Backing up the lakehouse
  backup: before upgrade 0.19.0 -> 0.20.0
  stack: adopt catalog.data
Stopping the phlo 0.19.0 stack
  $ uv run --frozen --no-sync phlo services stop --profile api  (in ROOT, at most 600 s)
Installing phlo 0.20.0 into the project
  $ uv sync --frozen  (in ROOT, at most 1800 s)
Rewriting phlo.yaml from format 1 to 2
  $ uv run --frozen --no-sync phlo migrate config --write --expect-sha256 SHA  (in ROOT)
Updating generated service files
  $ uv run --frozen --no-sync phlo services upgrade --dry-run --major-by-upgrade --previous-generated ROOT/.phlo/upgrades/TOKEN/previous-generated --output ROOT/.phlo/upgrades/TOKEN/stack-apply.json  (in ROOT)
  $ uv run --frozen --no-sync phlo services upgrade --apply ROOT/.phlo/upgrades/TOKEN/stack-apply.json --confirm SHA --major-by-upgrade --previous-generated ROOT/.phlo/upgrades/TOKEN/previous-generated  (in ROOT)
Moving PostgreSQL 18 data to PostgreSQL 19 from backup 20261202T000000Z-abcdef
  reload postgres from 20261202T000000Z-abcdef
Running data migrations
Starting the phlo 0.20.0 stack
  $ uv run --frozen --no-sync phlo services start  (in ROOT, at most 3600 s)
  $ uv run --frozen --no-sync phlo services start --profile api  (in ROOT, at most 3600 s)
Checking services and data
  stack: wait up to 600 s for dagster, minio, phlo-api, postgres
  stack: count rows
backup_id: "20261202T000000Z-abcdef"
error: null
migrations: []
profiles: ["api"]
reloading: ["postgres"]
reloads: {"postgres": {"kept_volumes": ["lakehouse_postgres-data-before-x"], "to_version": "19.0"}}
running_services: ["dagster", "minio", "phlo-api", "postgres"]
state: "applied"
steps: "check backup stop packages config files reload-postgres migrate start verify"
table_counts: {"raw.events": 2}
token: "TOKEN"
"""
    )


def test_an_upgrade_of_a_stack_that_is_down(tmp_path: Path) -> None:
    lakehouse = Lakehouse(tmp_path, ())
    token = lakehouse.planned()
    lakehouse.stack.running_before = {"dagster"}
    apply_upgrade(lakehouse.context(), token)
    assert (
        told(lakehouse, record(lakehouse, token))
        == """\
Counting table rows before the upgrade
Backing up the lakehouse
  backup: before upgrade 0.19.0 -> 0.20.0
  stack: adopt catalog.data
Installing phlo 0.20.0 into the project
  $ uv sync --frozen  (in ROOT, at most 1800 s)
Updating generated service files
  $ uv run --frozen --no-sync phlo services upgrade --dry-run --major-by-upgrade --output ROOT/.phlo/upgrades/TOKEN/stack-apply.json  (in ROOT)
  $ uv run --frozen --no-sync phlo services upgrade --apply ROOT/.phlo/upgrades/TOKEN/stack-apply.json --confirm SHA --major-by-upgrade  (in ROOT)
Running data migrations
  $ uv run --frozen --no-sync phlo services start --service postgres,minio  (in ROOT, at most 1800 s)
  stack: wait up to 600 s for postgres, minio
Applying migration dagster.instance: dagster storage
  stack: run dagster instance migrate in dagster, profiles []
Starting the phlo 0.20.0 stack
  $ uv run --frozen --no-sync phlo services start  (in ROOT, at most 3600 s)
Checking services and data
  stack: wait up to 600 s for dagster
Stopping the stack again, as it was before the upgrade
  $ uv run --frozen --no-sync phlo services stop  (in ROOT, at most 600 s)
backup_id: "20261202T000000Z-abcdef"
error: null
migrations: [{"id": "api.004", "outcome": "skipped: service not in this stack"}, {"id": "dagster.instance", "outcome": "applied"}]
profiles: []
reloading: []
reloads: {}
running_services: []
state: "applied"
steps: "check backup packages files migrate start verify stop"
table_counts: null
token: "TOKEN"
"""
    )


def test_an_upgrade_that_fails_after_the_database_moved(lakehouse: Lakehouse) -> None:
    lakehouse.world.stack_images = {"postgres": ("postgres:18.1", "postgres:19.0")}
    token = lakehouse.planned()
    lakehouse.stack.oneoff[("dagster", "instance", "migrate")] = [2]
    problem = refused(lambda: apply_upgrade(lakehouse.context(), token))
    assert (
        told(lakehouse, problem, record(lakehouse, token))
        == """\
  stack: wait up to 0 s for dagster, minio, phlo-api, postgres
Counting table rows before the upgrade
  stack: count rows
Backing up the lakehouse
  backup: before upgrade 0.19.0 -> 0.20.0
  stack: adopt catalog.data
Stopping the phlo 0.19.0 stack
  $ uv run --frozen --no-sync phlo services stop --profile api  (in ROOT, at most 600 s)
Installing phlo 0.20.0 into the project
  $ uv sync --frozen  (in ROOT, at most 1800 s)
Updating generated service files
  $ uv run --frozen --no-sync phlo services upgrade --dry-run --major-by-upgrade --output ROOT/.phlo/upgrades/TOKEN/stack-apply.json  (in ROOT)
  $ uv run --frozen --no-sync phlo services upgrade --apply ROOT/.phlo/upgrades/TOKEN/stack-apply.json --confirm SHA --major-by-upgrade  (in ROOT)
Moving PostgreSQL 18 data to PostgreSQL 19 from backup 20261202T000000Z-abcdef
  reload postgres from 20261202T000000Z-abcdef
Running data migrations
  $ uv run --frozen --no-sync phlo services start --service postgres,minio  (in ROOT, at most 1800 s)
  stack: wait up to 600 s for postgres, minio
  stack: run check in phlo-api, profiles ['api']
Applying migration dagster.instance: dagster storage
  stack: run dagster instance migrate in dagster, profiles ['api']
Upgrade failed; rolling back to phlo 0.19.0
Stopping the stack
  stack: stop every container
Restoring the package lock and generated files
Reinstalling phlo 0.19.0
  $ uv sync --frozen  (in ROOT, at most 1800 s)
Restoring backup 20261202T000000Z-abcdef
  restore 20261202T000000Z-abcdef, options {'fresh_postgres': True}
Starting the phlo 0.19.0 stack
  $ uv run --frozen --no-sync phlo services start  (in ROOT, at most 3600 s)
  $ uv run --frozen --no-sync phlo services start --profile api  (in ROOT, at most 3600 s)
  stack: wait up to 600 s for dagster, minio, phlo-api, postgres
  stack: count rows
UpgradeError: upgrade to phlo 0.20.0 failed and was rolled back to phlo 0.19.0:
migration dagster.instance failed (exit 2):
boom
backup_id: "20261202T000000Z-abcdef"
error: "migration dagster.instance failed (exit 2):\\nboom"
migrations: []
profiles: ["api"]
reloading: ["postgres"]
reloads: {"postgres": {"kept_volumes": ["lakehouse_postgres-data-before-x"], "to_version": "19.0"}}
running_services: ["dagster", "minio", "phlo-api", "postgres"]
state: "rolled_back"
steps: "check backup stop packages files reload-postgres migrate rollback-stop rollback-files rollback-packages rollback-data rollback-start"
table_counts: {"raw.events": 2}
token: "TOKEN"
"""
    )


def test_an_upgrade_whose_way_back_fails_too(lakehouse: Lakehouse) -> None:
    token = lakehouse.planned()
    lakehouse.world.fail["services upgrade --apply"] = _FAILED
    lakehouse.backups.fail_restore = True
    problem = refused(lambda: apply_upgrade(lakehouse.context(), token))
    assert (
        told(lakehouse, problem, record(lakehouse, token))
        == """\
  stack: wait up to 0 s for dagster, minio, phlo-api, postgres
Counting table rows before the upgrade
  stack: count rows
Backing up the lakehouse
  backup: before upgrade 0.19.0 -> 0.20.0
  stack: adopt catalog.data
Stopping the phlo 0.19.0 stack
  $ uv run --frozen --no-sync phlo services stop --profile api  (in ROOT, at most 600 s)
Installing phlo 0.20.0 into the project
  $ uv sync --frozen  (in ROOT, at most 1800 s)
Updating generated service files
  $ uv run --frozen --no-sync phlo services upgrade --dry-run --major-by-upgrade --output ROOT/.phlo/upgrades/TOKEN/stack-apply.json  (in ROOT)
  $ uv run --frozen --no-sync phlo services upgrade --apply ROOT/.phlo/upgrades/TOKEN/stack-apply.json --confirm SHA --major-by-upgrade  (in ROOT)
Upgrade failed; rolling back to phlo 0.19.0
Stopping the stack
  stack: stop every container
Restoring the package lock and generated files
Reinstalling phlo 0.19.0
  $ uv sync --frozen  (in ROOT, at most 1800 s)
Restoring backup 20261202T000000Z-abcdef
  restore 20261202T000000Z-abcdef, options {}
UpgradeError: upgrade failed and so did the rollback:
updating generated service files failed (exit 1):
it is broken
rollback: restore exploded
hint: backup 20261202T000000Z-abcdef and the file snapshot in ROOT/.phlo/upgrades/TOKEN are intact; fix the cause and run `phlo upgrade rollback TOKEN --confirm TOKEN`
backup_id: "20261202T000000Z-abcdef"
error: "updating generated service files failed (exit 1):\\nit is broken\\nrollback: restore exploded"
migrations: []
profiles: ["api"]
reloading: []
reloads: {}
running_services: ["dagster", "minio", "phlo-api", "postgres"]
state: "rollback_failed"
steps: "check backup stop packages files rollback-stop rollback-files rollback-packages rollback-data"
table_counts: {"raw.events": 2}
token: "TOKEN"
"""
    )


def test_a_failed_upgrade_that_is_left_as_it_is(lakehouse: Lakehouse) -> None:
    token = lakehouse.planned()
    lakehouse.world.fail["uv sync"] = _FAILED
    ctx = lakehouse.context()
    problem = refused(lambda: apply_upgrade(ctx, token, rollback_on_failure=False))
    again = refused(lambda: apply_upgrade(ctx, token))
    assert (
        told(lakehouse, problem, again)
        == """\
  stack: wait up to 0 s for dagster, minio, phlo-api, postgres
Counting table rows before the upgrade
  stack: count rows
Backing up the lakehouse
  backup: before upgrade 0.19.0 -> 0.20.0
  stack: adopt catalog.data
Stopping the phlo 0.19.0 stack
  $ uv run --frozen --no-sync phlo services stop --profile api  (in ROOT, at most 600 s)
Installing phlo 0.20.0 into the project
  $ uv sync --frozen  (in ROOT, at most 1800 s)
UpgradeError: installing the upgraded packages failed (exit 1):
it is broken (left as failed; run `phlo upgrade rollback TOKEN --confirm TOKEN`)
UpgradeError: upgrade TOKEN is failed
hint: run `phlo upgrade rollback TOKEN --confirm TOKEN` before trying again
"""
    )


def test_an_upgrade_that_stops_before_it_changes_anything(lakehouse: Lakehouse) -> None:
    lakehouse.run_starters = ("dagster",)
    token = lakehouse.planned()
    lakehouse.backups.fail_create = True
    problem = refused(lambda: apply_upgrade(lakehouse.context(), token))
    assert (
        told(lakehouse, problem, record(lakehouse, token))
        == """\
  stack: wait up to 0 s for dagster, minio, phlo-api, postgres
Holding scheduled runs until the upgrade is done
  stack: stop dagster, profiles ['api']
Counting table rows before the upgrade
  stack: count rows
Backing up the lakehouse
  backup: before upgrade 0.19.0 -> 0.20.0
  stack: start dagster, profiles ['api']
UpgradeError: RuntimeError: disk full (nothing was changed)
backup_id: null
error: "disk full"
migrations: []
profiles: ["api"]
reloading: []
reloads: {}
running_services: ["dagster", "minio", "phlo-api", "postgres"]
state: "aborted"
steps: "hold check backup"
table_counts: {"raw.events": 2}
token: "TOKEN"
"""
    )


def test_going_back(lakehouse: Lakehouse) -> None:
    token = lakehouse.planned()
    apply_upgrade(lakehouse.context(), token)
    lakehouse.said.clear()
    unconfirmed = refused(lambda: rollback_upgrade(lakehouse.context(), token, confirm="yes"))
    rollback_upgrade(lakehouse.context(), token, confirm=token)
    twice = refused(lambda: rollback_upgrade(lakehouse.context(), token, confirm=token))
    assert (
        told(lakehouse, unconfirmed, twice, record(lakehouse, token))
        == """\
Stopping the stack
  stack: stop every container
Restoring the package lock and generated files
Reinstalling phlo 0.19.0
  $ uv sync --frozen  (in ROOT, at most 1800 s)
Restoring backup 20261202T000000Z-abcdef
  restore 20261202T000000Z-abcdef, options {}
Starting the phlo 0.19.0 stack
  $ uv run --frozen --no-sync phlo services start  (in ROOT, at most 3600 s)
  $ uv run --frozen --no-sync phlo services start --profile api  (in ROOT, at most 3600 s)
  stack: wait up to 600 s for dagster, minio, phlo-api, postgres
  stack: count rows
UpgradeError: rollback needs --confirm with the upgrade token
hint: it discards everything written since the upgrade started
UpgradeError: upgrade TOKEN is rolled_back; there is nothing to roll back
backup_id: "20261202T000000Z-abcdef"
error: null
migrations: [{"id": "api.004", "outcome": "already compatible"}, {"id": "dagster.instance", "outcome": "applied"}]
profiles: ["api"]
reloading: []
reloads: {}
running_services: ["dagster", "minio", "phlo-api", "postgres"]
state: "rolled_back"
steps: "check backup stop packages files migrate start verify rollback-stop rollback-files rollback-packages rollback-data rollback-start"
table_counts: {"raw.events": 2}
token: "TOKEN"
"""
    )


def test_going_back_that_fails_can_be_tried_again(lakehouse: Lakehouse) -> None:
    token = lakehouse.planned()
    apply_upgrade(lakehouse.context(), token)
    lakehouse.world.fail["uv sync"] = _FAILED
    first = refused(lambda: rollback_upgrade(lakehouse.context(), token, confirm=token))
    state = json.loads(saved(lakehouse, token, "journal.json"))
    assert (state["state"], state["error"]) == (
        "rollback_failed",
        "rollback: reinstalling the previous packages failed (exit 1):\nit is broken",
    )
    assert first == (
        "UpgradeError: reinstalling the previous packages failed (exit 1):\nit is broken "
        "(the backup and file snapshot are intact)"
    )
    assert rollback_upgrade(lakehouse.context(), token, confirm=token).state == "rolled_back"
    assert json.loads(saved(lakehouse, token, "journal.json"))["error"] is None


def _component(state: str) -> str:
    pending = state != "current"
    component = {
        "component": "phlo-api",
        "current": 4 if pending else 5,
        "head": 5,
        "pending": [5] if pending else [],
    }
    return json.dumps({"state": state, "components": [component]})


def test_a_metadata_migration(lakehouse: Lakehouse) -> None:
    lakehouse.migrations = (_API, _SCHEMA)
    lakehouse.stack.oneoff[("schema", "--check")] = [1, 1, 0]
    lakehouse.stack.oneoff_stdout[("schema", "--check")] = _component("pending")
    done = engine.migrate_metadata_schema(lakehouse.context())
    assert (
        told(lakehouse, json.dumps(done, indent=1))
        == """\
  stack: wait up to 600 s for postgres
  stack: run schema --check in phlo-api, profiles ['api']
Backing up the lakehouse
  backup: before metadata schema migration
Stopping the stack
  $ uv run --frozen --no-sync phlo services stop --profile api  (in ROOT, at most 600 s)
  $ uv run --frozen --no-sync phlo services start --service postgres  (in ROOT, at most 1800 s)
  stack: wait up to 600 s for postgres
  stack: run schema --check in phlo-api, profiles ['api']
Applying migration api.metadata-schema: metadata schema
  stack: run schema --apply in phlo-api, profiles ['api']
  stack: run schema --check in phlo-api, profiles ['api']
Starting the stack again
  $ uv run --frozen --no-sync phlo services start  (in ROOT, at most 3600 s)
  $ uv run --frozen --no-sync phlo services start --profile api  (in ROOT, at most 3600 s)
  stack: wait up to 600 s for dagster, minio, phlo-api, postgres
{
 "state": "applied",
 "backup_id": "20261202T000000Z-abcdef",
 "outcome": [
  {
   "id": "api.metadata-schema",
   "outcome": "applied"
  }
 ]
}
"""
    )


def test_a_metadata_migration_of_a_stack_that_is_down(tmp_path: Path) -> None:
    lakehouse = Lakehouse(tmp_path, ())
    compose = "services:\n  phlo-api:\n    image: api\n  web:\n    profiles: [ui]\n"
    (lakehouse.root / ".phlo" / "docker-compose.yml").write_text(compose)
    lakehouse.migrations = (_SCHEMA,)
    lakehouse.stack.running_before = {"postgres"}
    lakehouse.stack.oneoff[("schema", "--check")] = [1, 1, 0]
    lakehouse.stack.oneoff_stdout[("schema", "--check")] = _component("pending")
    done = engine.migrate_metadata_schema(lakehouse.context())
    assert (
        told(lakehouse, json.dumps(done, indent=1))
        == """\
  $ uv run --frozen --no-sync phlo services start --service postgres  (in ROOT, at most 1800 s)
  stack: wait up to 600 s for postgres
  stack: run schema --check in phlo-api, profiles ['api']
Backing up the lakehouse
  backup: before metadata schema migration
Stopping the stack
  $ uv run --frozen --no-sync phlo services stop  (in ROOT, at most 600 s)
  $ uv run --frozen --no-sync phlo services start --service postgres  (in ROOT, at most 1800 s)
  stack: wait up to 600 s for postgres
  stack: run schema --check in phlo-api, profiles []
Applying migration api.metadata-schema: metadata schema
  stack: run schema --apply in phlo-api, profiles []
  stack: run schema --check in phlo-api, profiles []
  $ uv run --frozen --no-sync phlo services stop  (in ROOT, at most 600 s)
{
 "state": "applied",
 "backup_id": "20261202T000000Z-abcdef",
 "outcome": [
  {
   "id": "api.metadata-schema",
   "outcome": "applied"
  }
 ]
}
"""
    )


def test_a_metadata_migration_that_fails(lakehouse: Lakehouse) -> None:
    lakehouse.migrations = (_SCHEMA,)
    lakehouse.stack.oneoff[("schema", "--check")] = [1]
    lakehouse.stack.oneoff[("schema", "--apply")] = [3]
    lakehouse.stack.oneoff_stdout[("schema", "--check")] = _component("pending")
    problem = refused(lambda: engine.migrate_metadata_schema(lakehouse.context()))
    assert (
        told(lakehouse, problem)
        == """\
  stack: wait up to 600 s for postgres
  stack: run schema --check in phlo-api, profiles ['api']
Backing up the lakehouse
  backup: before metadata schema migration
Stopping the stack
  $ uv run --frozen --no-sync phlo services stop --profile api  (in ROOT, at most 600 s)
  $ uv run --frozen --no-sync phlo services start --service postgres  (in ROOT, at most 1800 s)
  stack: wait up to 600 s for postgres
  stack: run schema --check in phlo-api, profiles ['api']
Applying migration api.metadata-schema: metadata schema
  stack: run schema --apply in phlo-api, profiles ['api']
UpgradeError: migration api.metadata-schema failed (exit 3):
boom
hint: the migration runs in one transaction, so the database is unchanged; backup 20261202T000000Z-abcdef was taken first. The stack was left stopped.
"""
    )


@pytest.mark.parametrize(
    ("missing", "said"),
    [
        ("uv.lock", "run `uv sync` so the project's packages are locked"),
        (".phlo/docker-compose.yml", "run `phlo services init` first"),
        ("pyproject.toml", None),
    ],
)
def test_a_project_that_lacks_a_file_is_told_which(
    lakehouse: Lakehouse, missing: str, said: str | None
) -> None:
    (lakehouse.root / missing).unlink()
    hint = f"\nhint: {said}" if said else ""
    expected = f"UpgradeError: not an upgradable phlo project: missing {missing}{hint}"
    assert refused(lambda: plan_upgrade(lakehouse.context())) == expected
    assert refused(lambda: engine.locked_release(lakehouse.root)) == expected


def _another_project(plan: dict[str, Any]) -> None:
    plan["project_root"] = "/elsewhere"


def _another_format(plan: dict[str, Any]) -> None:
    plan["schema_version"] = 3


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (_another_project, "the upgrade plan does not belong to this project or was edited"),
        (_another_format, "this upgrade plan was written by another phlo; plan again"),
    ],
)
def test_a_plan_of_something_else_is_not_applied(
    lakehouse: Lakehouse, change: Callable[[dict[str, Any]], None], said: str
) -> None:
    token = lakehouse.planned()
    path = lakehouse.root / ".phlo" / "upgrades" / token / "plan.json"
    plan = json.loads(path.read_text())
    change(plan)
    path.write_text(json.dumps(plan))
    assert refused(lambda: load_plan(lakehouse.root, token)) == f"UpgradeError: {said}"


def test_a_plan_is_found_by_its_token_or_as_the_newest(lakehouse: Lakehouse) -> None:
    root = lakehouse.root
    none = "UpgradeError: no upgrade has been planned\nhint: run `phlo upgrade plan`"
    assert refused(lambda: load_plan(root)) == none
    assert refused(lambda: load_plan(root, "../x")) == (
        "UpgradeError: not an upgrade plan token: '../x'"
    )
    assert refused(lambda: load_plan(root, "abc")) == (
        "UpgradeError: no upgrade plan abc\nhint: run `phlo upgrade plan`"
    )
    token = lakehouse.planned()
    assert load_plan(root).token == load_plan(root, token).token == token


def test_only_the_owner_can_read_what_an_upgrade_keeps(lakehouse: Lakehouse) -> None:
    lock = lakehouse.root / "uv.lock"
    lock.chmod(0o640)
    token = lakehouse.planned()
    apply_upgrade(lakehouse.context(), token)
    assert lock.stat().st_mode & 0o777 == 0o640
    upgrades = lakehouse.root / ".phlo" / "upgrades"
    kept = upgrades / token
    modes = {
        path.relative_to(upgrades).as_posix().replace(token, "TOKEN"): oct(
            path.stat().st_mode & 0o777
        )
        for path in (
            upgrades,
            kept / "project",
            kept / "plan.json",
            kept / "journal.json",
            kept / "snapshot" / "manifest.json",
            kept / "snapshot" / "files" / "uv.lock",
        )
    }
    assert modes == {
        ".": "0o700",
        "TOKEN/project": "0o700",
        "TOKEN/plan.json": "0o600",
        "TOKEN/journal.json": "0o600",
        "TOKEN/snapshot/manifest.json": "0o600",
        "TOKEN/snapshot/files/uv.lock": "0o600",
    }
    lock.write_text("changed")
    lock.chmod(0o600)
    rollback_upgrade(lakehouse.context(), token, confirm=token)
    assert lock.read_text() == _lock(OLD)
    assert lock.stat().st_mode & 0o777 == 0o640


class Containers:
    """A container engine that holds the catalogue's data inside a container."""

    name = "docker"

    def __init__(self) -> None:
        self.said: list[str] = []
        self.answers = {
            "volume inspect": CommandResult(1, "", "no such volume"),
            "inspect lake-db-1": CommandResult(0, "catalog:1\n"),
            "inspect lake-pg-1": CommandResult(0, "postgres:18\n"),
        }
        self.names = {"catalog-db": "lake-db-1", "postgres": "lake-pg-1"}
        self.sent = (0, b"")
        self.unpacked = (0, b"")
        self.still_sending = False

    def run(self, argv: Sequence[str], *, cwd: Path, timeout: float | None = None) -> CommandResult:
        limit = f"  (at most {timeout} s)" if timeout else ""
        self.said.append(f"$ {' '.join(argv)}{limit}")
        if argv[1] == "ps":
            asked = argv[6].removeprefix("label=com.docker.compose.service=")
            return CommandResult(0, self.names.get(asked, ""))
        for start, answer in self.answers.items():
            if " ".join(argv[1:]).startswith(start) or f"{argv[1]} {argv[-1]}" == start:
                return answer
        return CommandResult(0)

    def Popen(self, argv: Sequence[str], **options: Any) -> Any:
        assert options == {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
        self.said.append(f"$ {' '.join(argv)} |")
        self.pipe = io.BytesIO(b"archive")
        return SimpleNamespace(
            stdout=self.pipe,
            stderr=io.BytesIO(self.sent[1]),
            wait=lambda timeout=None: (
                self.said.append(f"(wait at most {timeout} s)") or self.sent[0]
            ),
            poll=lambda: None if self.still_sending else self.sent[0],
            kill=lambda: self.said.append("(killed the sender)"),
        )

    def unpack(self, argv: Sequence[str], **options: Any) -> subprocess.CompletedProcess:
        assert options.pop("stdin") is self.pipe
        assert options == {"capture_output": True, "timeout": 3600, "check": False}
        self.said.append(f"    {' '.join(argv)}")
        return subprocess.CompletedProcess(argv, self.unpacked[0], b"", self.unpacked[1])


@pytest.fixture
def containers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Containers:
    made = Containers()
    (tmp_path / "phlo.yaml").write_text("name: lake\n")
    monkeypatch.setattr(container_backend, "select_project_container_backend", lambda: made)
    pipes = SimpleNamespace(PIPE=subprocess.PIPE, Popen=made.Popen, run=made.unpack)
    monkeypatch.setattr(engine, "subprocess", pipes)
    return made


def adopted(containers: Containers, root: Path) -> str:
    """The commands that move the catalogue's data, with how it ended."""
    try:
        moved = engine.ComposeStack(root, containers.run).adopt(ADOPTIONS[0])
        ended = f"moved: {moved}"
    except UpgradeError as exc:
        ended = f"UpgradeError: {exc}"
    return "\n".join([*containers.said, ended]) + "\n"


def test_data_inside_a_container_moves_onto_a_volume(
    containers: Containers, tmp_path: Path
) -> None:
    assert (
        adopted(containers, tmp_path)
        == """\
$ docker volume inspect lake_catalog-data
$ docker ps --all --filter label=com.docker.compose.project=lake --filter label=com.docker.compose.service=catalog-db --format {{.Names}}
$ docker inspect --format {{.Config.Image}} lake-db-1
$ docker ps --all --filter label=com.docker.compose.project=lake --filter label=com.docker.compose.service=postgres --format {{.Names}}
$ docker inspect --format {{.Config.Image}} lake-pg-1
$ docker stop lake-db-1  (at most 600 s)
$ docker volume create --label com.docker.compose.project=lake --label com.docker.compose.volume=catalog-data lake_catalog-data
$ docker cp lake-db-1:/var/lib/catalog/. - |
    docker run --rm --name lake-adopt-catalog-data -i --network none --user 0:0 --entrypoint tar -v lake_catalog-data:/volume postgres:18 -C /volume -xpf -
(wait at most 60 s)
moved: True
"""
    )


def test_data_moves_with_the_services_own_image_where_there_is_no_postgres(
    containers: Containers, tmp_path: Path
) -> None:
    del containers.names["postgres"]
    assert " catalog:1 -C /volume -xpf -\n" in adopted(containers, tmp_path)


@pytest.mark.parametrize("answer", [CommandResult(1), CommandResult(0, "\n")])
def test_an_image_of_postgres_that_is_not_known_is_not_used(
    containers: Containers, tmp_path: Path, answer: CommandResult
) -> None:
    containers.answers["inspect lake-pg-1"] = answer
    assert " catalog:1 -C /volume -xpf -\n" in adopted(containers, tmp_path)


@pytest.mark.parametrize(
    ("sent", "unpacked", "said"),
    [
        ((1, b"no space to read"), (0, b""), "no space to read"),
        ((0, b""), (2, b"no space to write"), "no space to write"),
    ],
)
def test_a_copy_that_fails_leaves_no_volume(
    containers: Containers,
    tmp_path: Path,
    sent: tuple[int, bytes],
    unpacked: tuple[int, bytes],
    said: str,
) -> None:
    containers.sent, containers.unpacked = sent, unpacked
    after = adopted(containers, tmp_path).split("(wait at most 60 s)\n")[1]
    assert after == (
        "$ docker rm --force lake-adopt-catalog-data\n"
        "$ docker volume rm lake_catalog-data\n"
        f"UpgradeError: could not move the catalogue onto the catalog-data volume:\n{said}\n"
    )


def test_a_copy_that_still_runs_is_ended_and_a_volume_that_stays_is_named(
    containers: Containers, tmp_path: Path
) -> None:
    containers.sent = (1, b"")
    containers.still_sending = True
    containers.answers["volume rm"] = CommandResult(1, "", "volume is in use")
    after = adopted(containers, tmp_path).split("(wait at most 60 s)\n")[1]
    assert after == (
        "(killed the sender)\n"
        "(wait at most None s)\n"
        "$ docker rm --force lake-adopt-catalog-data\n"
        "$ docker volume rm lake_catalog-data\n"
        "UpgradeError: the catalogue was only partly copied and the lake_catalog-data volume could "
        "not be removed; remove it with `docker volume rm lake_catalog-data` before upgrading "
        "again:\nvolume is in use\n"
    )


@pytest.mark.parametrize(
    ("step", "said"),
    [
        ("inspect lake-db-1", "could not inspect lake-db-1"),
        ("stop lake-db-1", "could not stop lake-db-1"),
        ("volume create", "could not create volume lake_catalog-data"),
    ],
)
def test_a_step_that_fails_before_the_copy_ends_it(
    containers: Containers, tmp_path: Path, step: str, said: str
) -> None:
    containers.answers[step] = CommandResult(1, "", "daemon is away")
    lines = adopted(containers, tmp_path).splitlines()
    assert lines[-2:] == [f"UpgradeError: {said}:", "daemon is away"]
    assert " cp " not in "".join(lines)


def test_a_snapshot_never_follows_a_link(lakehouse: Lakehouse) -> None:
    token = lakehouse.planned()
    record = lakehouse.root / ".phlo" / "upgrade-baseline.json"
    record.rename(lakehouse.root / "elsewhere.json")
    record.symlink_to(lakehouse.root / "elsewhere.json")
    assert refused(lambda: apply_upgrade(lakehouse.context(), token)) == (
        "UpgradeError: refusing to snapshot symlinked .phlo/upgrade-baseline.json "
        "(nothing was changed)"
    )
    assert lakehouse.backups.created == []


def test_an_earlier_try_leaves_nothing_in_the_snapshot(lakehouse: Lakehouse) -> None:
    lakehouse.backups.fail_create = True
    token = lakehouse.planned()
    refused(lambda: apply_upgrade(lakehouse.context(), token))
    snapshot = lakehouse.root / ".phlo" / "upgrades" / token / "snapshot"
    (snapshot / "old").write_text("")
    lakehouse.backups.fail_create = False
    apply_upgrade(lakehouse.context(), token)
    assert sorted(path.name for path in snapshot.iterdir()) == ["files", "manifest.json"]


def test_a_stack_that_does_not_stop_is_not_upgraded(
    lakehouse: Lakehouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = lakehouse.planned()
    lakehouse.world.fail["services stop"] = _FAILED
    monkeypatch.setattr(lakehouse.stack, "stop_all", lambda: lakehouse.said.append("stop all"))
    problem = refused(lambda: apply_upgrade(lakehouse.context(), token))
    assert "\ncould not stop the stack" in problem
    assert lakehouse.said.count("stop all") == 2  # Before giving up, and to go back.


def test_only_the_release_of_the_plan_applies_it_or_goes_back(lakehouse: Lakehouse) -> None:
    token = lakehouse.planned()
    ctx = lakehouse.context()
    ctx.installed = OLD.get
    said = "DriverMismatch: phlo upgrade must run from phlo 0.20.0, the release it installs"
    assert refused(lambda: apply_upgrade(ctx, token)).startswith(said)
    apply_upgrade(lakehouse.context(), token)
    assert refused(lambda: rollback_upgrade(ctx, token, confirm=token)).startswith(said)
    assert engine.load_journal(lakehouse.root, token).state == "applied"


@pytest.mark.parametrize(
    ("policy", "images", "changes"),
    [
        ("reload-from-backup", ("postgres:18.1", "postgres:19.0"), {"db": {"from": 18, "to": 19}}),
        ("reload-from-backup", ("postgres:18.1", "postgres:18.2"), {}),
        ("reload-from-backup", ("postgres:18.1", None), {}),
        ("reload-from-backup", (None, "postgres:19.0"), {}),
        ("reload-from-backup", (), {}),
        (None, ("postgres:18.1", "postgres:19.0"), {}),
    ],
)
def test_which_services_have_their_data_loaded_again(
    lakehouse: Lakehouse, policy: Any, images: tuple[str | None, ...], changes: dict[str, Any]
) -> None:
    ctx = lakehouse.context()
    ctx.policies = {"db": SimpleNamespace(major_change=policy)}
    assert engine._major_changes(ctx, {"db": images}) == changes


def test_what_a_failed_command_said() -> None:
    said = CommandResult(1, "Pulling\nError: first", "Error: no room\n  on /data\n\nRun: phlo x")
    assert said.reason() == "no room\n  on /data"
    assert CommandResult(1, "a\nb", "c").reason() == "a\nb\nc"
    assert CommandResult(1, "\n".join(map(str, range(40)))).tail().splitlines() == [
        str(number) for number in range(15, 40)
    ]


def test_a_command_does_not_run_in_the_environment_of_phlo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VIRTUAL_ENV", "/elsewhere")
    ask = "import os, sys; print(os.environ.get('VIRTUAL_ENV'), os.getcwd()); sys.exit(3)"
    asked = [sys.executable, "-c", ask]
    assert engine.subprocess_runner(asked, cwd=tmp_path) == CommandResult(
        3, f"None {tmp_path}\n", ""
    )
    missing = engine.subprocess_runner(["phlo-no-such-tool"], cwd=tmp_path)
    assert missing.returncode == 127 and missing.stderr.startswith("phlo-no-such-tool: not found")
    slow = [sys.executable, "-c", "import threading; threading.Event().wait()"]
    late = engine.subprocess_runner(slow, cwd=tmp_path, timeout=0.2)
    assert (late.returncode, late.stderr) == (124, "timed out after 0.2s")


def test_a_plan_ends_when_the_old_service_files_cannot_be_made_again(
    lakehouse: Lakehouse,
) -> None:
    (lakehouse.root / ".phlo" / "upgrade-baseline.json").unlink()
    lakehouse.world.fail["services init"] = _FAILED
    assert refused(lambda: plan_upgrade(lakehouse.context())) == (
        "UpgradeError: rendering the installed release's service files failed (exit 1):\n"
        "Error: it is broken"
    )
    assert list((lakehouse.root / ".phlo" / "upgrades").iterdir()) == []
