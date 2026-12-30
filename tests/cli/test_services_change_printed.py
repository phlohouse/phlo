"""What `phlo services add` and `remove` say, ask of Compose, and leave in phlo.yaml."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from phlo.cli.commands.services import add, change_plan, first_start, processes, remove, running
from phlo.cli.commands.services.add import add_cmd
from phlo.cli.commands.services.remove import remove_cmd
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery

if TYPE_CHECKING:
    import click

Shown = Callable[..., str]

pytestmark = pytest.mark.usefixtures("installed_once")

ONCE = {"restart": "no"}
KNOWN = [
    ServiceDefinition(
        name="db",
        description="The database",
        default=True,
        image="db:1",
        client_of=["feeds"],
        compose={"environment": {"DB_PASSWORD": "${DB_PASSWORD}"}},
        env_vars={"DB_PASSWORD": {"secret": True, "default": "", "description": "Its password"}},
    ),
    ServiceDefinition(name="metrics", description="Numbers", profile="watch", image="metrics:1"),
    ServiceDefinition(
        name="charts",
        description="Pictures of the numbers",
        profile="watch",
        depends_on=["metrics", "charts-setup"],
        image="charts:1",
        compose={
            "ports": ["${CHARTS_PORT:-3999}:3000"],
            "environment": {"CHARTS_PASSWORD": "${CHARTS_PASSWORD}"},
        },
        env_vars={
            "CHARTS_PASSWORD": {"secret": True, "default": "", "description": "To sign in"},
            "CHARTS_PORT": {"default": 3999, "description": "Its page"},
        },
    ),
    ServiceDefinition(
        name="charts-setup", description="Prepares the pictures", image="charts:1", compose=ONCE
    ),
    ServiceDefinition(
        name="paging", description="Calls someone", depends_on=["charts"], image="paging:1"
    ),
    ServiceDefinition(
        name="door",
        description="Signs people in",
        image="door:1",
        compose={"environment": {"DOOR_ISSUER": "${DOOR_ISSUER:-}"}},
        env_vars={"DOOR_ISSUER": {"description": "Who knows the people"}},
    ),
    ServiceDefinition(
        name="feed",
        description="Tells the database where it is",
        image="feed:1",
        client_settings={"feeds": {"environment": {"FEED_URL": "http://feed"}}},
    ),
    ServiceDefinition(
        name="bucket", description="Files elsewhere", external=True, provides={"object_store": {}}
    ),
]


@pytest.fixture
def lake(shown: Shown, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A project with a database, and an engine that says what was asked of it."""
    state = SimpleNamespace(asked=[], failing=(), up=["db"], beside=[], taken=(), hooks=[])

    def compose(cmd: list[str], **_options: object) -> CompletedProcess[str]:
        asked = " ".join(cmd)
        if " ps " in asked:
            return CompletedProcess(cmd, 0, "\n".join(state.up), "")
        if " volume ls " in asked:
            return CompletedProcess(cmd, 0, "db-data", "")
        state.asked.append(asked)
        return CompletedProcess(cmd, int(any(word in asked for word in state.failing)), "", "")

    def base(*, profiles: tuple[str, ...] = (), **_options: object) -> list[str]:
        return ["compose", *(part for name in profiles for part in ("--profile", name))]

    def discover(discovery: ServiceDiscovery, refresh: bool = False) -> dict[str, object]:
        discovery._services = {service.name: service for service in KNOWN}
        return discovery._services

    monkeypatch.setattr(ServiceDiscovery, "discover", discover)
    for module in (running, first_start):
        monkeypatch.setattr(module, "run_compose", compose)
        monkeypatch.setattr(module, "compose_base_cmd", base)
    monkeypatch.setattr(
        running, "select_project_container_backend", lambda: SimpleNamespace(name="docker")
    )
    monkeypatch.setattr(first_start, "_wait_until_ready", lambda *_args: [])
    monkeypatch.setattr(
        first_start, "_stack", lambda: SimpleNamespace(wait_healthy=lambda *_args: None)
    )
    monkeypatch.setattr(
        first_start,
        "_run_service_hooks",
        lambda when, names, **_options: state.hooks.append((when, names)),
    )
    monkeypatch.setattr(
        change_plan, "_is_host_port_available", lambda port: port not in state.taken
    )
    monkeypatch.setattr(processes, "running", lambda _root: state.beside)
    monkeypatch.setattr(
        processes, "stop", lambda names: state.asked.append(f"stop processes {names}")
    )
    for module in (add, remove):
        monkeypatch.setattr(module, "get_project_name", lambda: "shop")
    (tmp_path / ".phlo").mkdir()
    assert shown(add_cmd, "db", "--no-start").startswith("[0]\n")
    state.asked.clear()
    return state


def settings() -> str:
    return Path("phlo.yaml").read_text()


@pytest.fixture
def told(shown: Shown, lake: SimpleNamespace) -> Shown:
    """All that a command printed, what it asked of the engine, and phlo.yaml if it changed."""

    def run(command: click.Command, *args: str) -> str:
        before = settings()
        text = shown(command, *args)
        engine = "".join(f"> {one}\n" for one in [*lake.asked, *map(str, lake.hooks)])
        return text + engine + (settings() if settings() != before else "")

    return run


@pytest.fixture
def watched(shown: Shown, lake: SimpleNamespace) -> SimpleNamespace:
    """The project with the pictures and what calls someone, all running."""
    assert shown(add_cmd, "paging", "--service", "charts", "--no-start").startswith("[0]\n")
    lake.asked.clear()
    lake.up = ["db", "metrics", "charts", "paging"]
    return lake


def test_what_adding_would_change(told: Shown) -> None:
    assert (
        told(add_cmd, "--check", "charts")
        == """\
[0]
Prepares with: charts-setup
Starts: charts, metrics
Changes: phlo.yaml
Nothing was changed.
"""
    )
    assert (
        told(add_cmd, "--check", "--json", "charts")
        == """\
[0]
reason_code = null
status = "success"
data.complete = true
data.no_containers = null
data.prepares = [{"description": "Prepares the pictures", "name": "charts-setup"}]
data.settings = [{"after": "name: shop\\n\\nservices:\\n  enabled:\\n  - charts\\n  - db\\n  disabled: []\\n", "before": "name: shop\\n\\nservices:\\n  enabled:\\n  - db\\n  disabled: []\\n", "path": "phlo.yaml"}]
data.starts = [{"description": "Pictures of the numbers", "name": "charts"}, {"description": "Numbers", "name": "metrics"}]
"""
    )
    assert (
        told(add_cmd, "--check", "door")
        == """\
[0]
Starts: door
Changes: phlo.yaml
door waits for DOOR_ISSUER: Who knows the people
Nothing was changed.
"""
    )
    assert (
        told(add_cmd, "--check", "db")
        == """\
[0]
Nothing would change.
Nothing was changed.
"""
    )
    assert (
        told(add_cmd, "--check", "watch")
        == """\
[0]
Prepares with: charts-setup
Starts: charts, metrics
Changes: phlo.yaml
Nothing was changed.
"""
    )


def test_add(told: Shown) -> None:
    assert (
        told(add_cmd, "charts")
        == """\
[0]
Updated: phlo.yaml
Added services: charts

Starting newly-added services...
Services added and started.
> compose up --quiet-pull -d --no-deps charts-setup charts metrics
> ('post_start', ['charts-setup', 'charts', 'metrics'])
name: shop

services:
  enabled:
  - charts
  - db
  disabled: []
"""
    )


def test_add_as_json(told: Shown) -> None:
    assert (
        told(add_cmd, "--json", "charts")
        == """\
[0]
reason_code = null
status = "success"
data.enabled = ["charts"]
data.installed_packages = false
data.services = ["charts"]
data.started = true
! Updated: phlo.yaml
! Added services: charts
!
! Starting newly-added services...
! Services added and started.
> compose up --quiet-pull -d --no-deps charts-setup charts metrics
> ('post_start', ['charts-setup', 'charts', 'metrics'])
name: shop

services:
  enabled:
  - charts
  - db
  disabled: []
"""
    )


def test_add_a_profile_by_its_name(told: Shown) -> None:
    assert (
        told(add_cmd, "watch")
        == """\
[0]
Updated: phlo.yaml
Added profiles: watch

Starting newly-added services...
Services added and started.
> compose --profile watch up --quiet-pull -d --no-deps charts-setup charts metrics
> ('post_start', ['charts-setup', 'charts', 'metrics'])
name: shop

services:
  enabled:
  - charts
  - db
  - metrics
  disabled: []
"""
    )


def test_add_without_starting(told: Shown) -> None:
    assert (
        told(add_cmd, "--profile", "watch", "--no-start")
        == """\
[0]
Updated: phlo.yaml
Added profiles: watch
name: shop

services:
  enabled:
  - charts
  - db
  - metrics
  disabled: []
"""
    )
    assert (
        told(add_cmd, "--service", "paging, db", "--service", "charts", "--no-start")
        == """\
[0]
Updated: phlo.yaml
Updated: .phlo/docker-compose.yml
Added services: paging, db, charts
name: shop

services:
  enabled:
  - charts
  - db
  - metrics
  - paging
  disabled: []
"""
    )


def test_add_what_waits_for_a_setting(told: Shown) -> None:
    assert (
        told(add_cmd, "door")
        == """\
[0]
Updated: phlo.yaml
Updated: .phlo/docker-compose.yml
Updated: .phlo/.env
Added services: door

door was added but not started until it is configured: set DOOR_ISSUER in .phlo/.env (or phlo.yaml env:).
Then run `phlo services start`.
name: shop

services:
  enabled:
  - db
  - door
  disabled: []
"""
    )
    assert (
        told(add_cmd, "door", "--service", "metrics")
        == """\
[0]
Updated: phlo.yaml
Added services: door, metrics

door was added but not started until it is configured: set DOOR_ISSUER in .phlo/.env (or phlo.yaml env:).
Then run `phlo services start`.
Starting newly-added services...
Services added and started.
> compose up --quiet-pull -d --no-deps metrics
> ('post_start', ['metrics'])
name: shop

services:
  enabled:
  - db
  - door
  - metrics
  disabled: []
"""
    )


def test_add_what_runs_elsewhere(told: Shown) -> None:
    assert (
        told(add_cmd, "bucket")
        == """\
[0]
Updated: phlo.yaml
Added services: bucket
bucket runs outside the stack and renders no container. To use it, set 'object_store:' with 'provider: bucket' in phlo.yaml.

name: shop

services:
  enabled:
  - bucket
  - db
  disabled: []
"""
    )


def test_add_nothing_known(told: Shown) -> None:
    assert (
        told(add_cmd)
        == """\
[1]
! Error: Specify a service name, --service, or --profile.
"""
    )
    assert (
        told(add_cmd, "nobody")
        == """\
[1]
! Error: Unknown service name(s): nobody
"""
    )
    assert (
        told(add_cmd, "--profile", "nobody")
        == """\
[1]
! Error: Invalid profile: nobody. Valid profile options: watch
"""
    )
    assert (
        told(add_cmd, "--check", "nobody")
        == """\
[1]
! Error: Unknown service name(s): nobody
"""
    )


def test_a_port_that_another_program_uses(told: Shown, lake: SimpleNamespace) -> None:
    lake.taken = (3999,)
    assert (
        told(add_cmd, "--check", "charts")
        == """\
[0]
Prepares with: charts-setup
Starts: charts, metrics
Changes: phlo.yaml
charts needs port 3999, which another program uses.
Nothing was changed.
"""
    )
    assert (
        told(add_cmd, "charts")
        == """\
[1]
! Error: charts needs port 3999, which another program on this computer uses. Nothing was changed.
!
! Run: phlo services ports
"""
    )
    assert (
        told(add_cmd, "charts", "--no-start")
        == """\
[0]
Updated: phlo.yaml
Added services: charts
name: shop

services:
  enabled:
  - charts
  - db
  disabled: []
"""
    )


def test_add_what_does_not_start(told: Shown, lake: SimpleNamespace) -> None:
    lake.failing = ("up --quiet-pull",)
    assert (
        told(add_cmd, "charts")
        == """\
[1]
Updated: phlo.yaml
Added services: charts

Starting newly-added services...
Putting the project back as it was...
! Error: charts-setup, charts, metrics did not start. This failed: compose up --quiet-pull -d --no-deps charts-setup charts metrics
! The project is as it was before.
> compose up --quiet-pull -d --no-deps charts-setup charts metrics
> compose --profile watch rm --stop --force charts-setup charts metrics
"""
    )


def test_add_again_what_was_removed(told: Shown, watched: SimpleNamespace) -> None:
    assert (
        told(remove_cmd, "metrics", "--yes", "--keep-running")
        == """\
[0]
Updated: .phlo/docker-compose.yml
Updated: .phlo/.env
Removed metrics, charts, paging from phlo.yaml.
! This removes metrics, charts, paging from phlo.yaml. Data volumes are kept.
name: shop

services:
  enabled:
  - db
  disabled:
  - charts
  - metrics
  - paging
"""
    )
    assert (
        told(add_cmd, "paging", "--no-start")
        == """\
[0]
Updated: phlo.yaml
Updated: .phlo/docker-compose.yml
Updated: .phlo/.env
Added services: paging
On again, because they are needed: charts, metrics
name: shop

services:
  enabled:
  - db
  - paging
  disabled: []
"""
    )


def test_what_removing_would_change(told: Shown, watched: SimpleNamespace) -> None:
    assert (
        told(remove_cmd, "--check", "charts")
        == """\
[0]
Stops: charts, metrics, paging
Changes: phlo.yaml
Nothing was changed.
"""
    )
    assert (
        told(remove_cmd, "--check", "--json", "charts")
        == """\
[0]
reason_code = null
status = "success"
data.complete = true
data.no_containers = null
data.settings = [{"after": "name: shop\\n\\nservices:\\n  enabled:\\n  - db\\n  disabled:\\n  - charts\\n  - paging\\n", "before": "name: shop\\n\\nservices:\\n  enabled:\\n  - charts\\n  - db\\n  - paging\\n  disabled: []\\n", "path": "phlo.yaml"}]
data.stops = [{"description": "Pictures of the numbers", "name": "charts"}, {"description": "Numbers", "name": "metrics"}, {"description": "Calls someone", "name": "paging"}]
"""
    )
    assert (
        told(remove_cmd, "--check", "paging")
        == """\
[0]
Stops: paging
Changes: phlo.yaml
Nothing was changed.
"""
    )
    assert (
        told(remove_cmd, "--check", "watch")
        == """\
[0]
Stops: charts, metrics, paging
Changes: phlo.yaml
Nothing was changed.
"""
    )


def test_remove(told: Shown, watched: SimpleNamespace) -> None:
    assert (
        told(remove_cmd, "charts", "--yes")
        == """\
[0]
Updated: .phlo/docker-compose.yml
Updated: .phlo/.env
Removed charts, paging from phlo.yaml.
! This removes charts, paging from phlo.yaml and stops charts, metrics, paging. Data volumes are kept.
! Stopping charts, metrics, paging...
> compose rm --stop --force charts paging charts-setup metrics
name: shop

services:
  enabled:
  - db
  disabled:
  - charts
  - paging
"""
    )


def test_remove_as_json(told: Shown, watched: SimpleNamespace) -> None:
    assert (
        told(remove_cmd, "paging", "--yes", "--json")
        == """\
[0]
reason_code = null
status = "success"
data.message = "Removed paging from phlo.yaml."
data.removed = ["paging"]
data.stopped = true
! This removes paging from phlo.yaml and stops paging. Data volumes are kept.
! Stopping paging...
! Updated: .phlo/docker-compose.yml
> compose rm --stop --force paging
name: shop

services:
  enabled:
  - charts
  - db
  disabled:
  - paging
"""
    )


def test_remove_a_profile_and_leave_it_running(told: Shown, watched: SimpleNamespace) -> None:
    assert (
        told(remove_cmd, "watch", "--yes", "--keep-running")
        == """\
[0]
Updated: .phlo/docker-compose.yml
Updated: .phlo/.env
Removed charts, metrics, paging from phlo.yaml.
! This removes charts, metrics, paging from phlo.yaml. Data volumes are kept.
name: shop

services:
  enabled:
  - db
  disabled:
  - charts
  - metrics
  - paging
"""
    )


def test_remove_what_does_not_stop(told: Shown, watched: SimpleNamespace) -> None:
    watched.failing = ("rm --stop",)
    assert (
        told(remove_cmd, "charts", "--yes")
        == """\
[0]
Updated: .phlo/docker-compose.yml
Updated: .phlo/.env
Removed charts, paging from phlo.yaml.
! This removes charts, paging from phlo.yaml and stops charts, metrics, paging. Data volumes are kept.
! Stopping charts, metrics, paging...
! Warning: Could not stop charts, metrics, paging.
> compose rm --stop --force charts paging charts-setup metrics
name: shop

services:
  enabled:
  - db
  disabled:
  - charts
  - paging
"""
    )


def test_remove_what_runs_beside_the_containers(told: Shown, watched: SimpleNamespace) -> None:
    watched.up.remove("paging")
    watched.beside = ["paging", "other"]
    assert (
        told(remove_cmd, "paging", "--yes")
        == """\
[0]
Updated: .phlo/docker-compose.yml
Removed paging from phlo.yaml.
! This removes paging from phlo.yaml. Data volumes are kept.
! Stopping paging...
> compose rm --stop --force paging
> stop processes ['paging']
name: shop

services:
  enabled:
  - charts
  - db
  disabled:
  - paging
"""
    )


def test_remove_without_an_answer(told: Shown, watched: SimpleNamespace) -> None:
    assert (
        told(remove_cmd, "charts")
        == """\
[2]
! This removes charts, paging from phlo.yaml and stops charts, metrics, paging. Data volumes are kept.
! Error: Confirmation required
!
! Review what it will change, then pass --yes to approve it.
"""
    )
    assert (
        told(remove_cmd, "paging")
        == """\
[2]
! This removes paging from phlo.yaml and stops paging. Data volumes are kept.
! Error: Confirmation required
!
! Review what it will change, then pass --yes to approve it.
"""
    )


def test_remove_nothing_known(told: Shown) -> None:
    assert (
        told(remove_cmd, "nobody", "--yes")
        == """\
[1]
! Error: service not found
!
! Service: nobody
!
! Run: phlo services list
"""
    )
    assert (
        told(remove_cmd, "nobody", "--check")
        == """\
[1]
! Error: service not found
!
! Service: nobody
!
! Run: phlo services list
"""
    )


def test_remove_what_no_package_has_any_more(told: Shown) -> None:
    Path("phlo.yaml").write_text(settings().replace("- db", "- db\n  - nobody"))
    assert (
        told(remove_cmd, "nobody", "--check")
        == """\
[0]
Changes: phlo.yaml
Nothing was changed.
"""
    )
    assert (
        told(remove_cmd, "nobody")
        == """\
[2]
! This removes nobody from phlo.yaml; no installed package provides it any more.
! Error: Confirmation required
!
! Review what it will change, then pass --yes to approve it.
"""
    )
    assert (
        told(remove_cmd, "nobody", "--yes")
        == """\
[0]
Removed nobody from phlo.yaml.
! This removes nobody from phlo.yaml; no installed package provides it any more.
name: shop

services:
  enabled:
  - db
  disabled: []
"""
    )


def test_remove_as_json_what_no_package_has_any_more(told: Shown) -> None:
    Path("phlo.yaml").write_text(settings().replace("- db", "- db\n  - nobody"))
    assert (
        told(remove_cmd, "nobody", "--yes", "--json")
        == """\
[0]
reason_code = null
status = "success"
data.message = "Removed nobody from phlo.yaml."
data.removed = ["nobody"]
data.uninstalled = true
! This removes nobody from phlo.yaml; no installed package provides it any more.
name: shop

services:
  enabled:
  - db
  disabled: []
"""
    )


def test_without_a_project(told: Shown) -> None:
    """A refused command does not make the folder that says a project is set up."""
    Path(".phlo").rename("away")
    assert (
        told(add_cmd, "charts")
        == """\
[1]
! Error: .phlo directory not found.
!
! Run: phlo services init
"""
    )
    assert (
        told(remove_cmd, "charts", "--yes")
        == """\
[1]
! Error: phlo services have not been initialized
!
! Missing: .phlo/
!
! Run: phlo services init
"""
    )


def test_what_runs_restarts_with_its_new_settings(told: Shown, lake: SimpleNamespace) -> None:
    assert (
        told(add_cmd, "feed", "--check")
        == """\
[0]
Starts: feed
Restarts: db
Changes: phlo.yaml
Nothing was changed.
"""
    )
    assert (
        told(add_cmd, "feed")
        == """\
[0]
Updated: phlo.yaml
Updated: .phlo/docker-compose.yml
Added services: feed

Starting newly-added services...
Services added and started.
> compose up --quiet-pull -d --no-deps feed
> compose up -d --no-deps db
> ('post_start', ['feed'])
name: shop

services:
  enabled:
  - db
  - feed
  disabled: []
"""
    )
    lake.up, lake.asked, lake.hooks = ["db", "feed"], [], []
    assert (
        told(remove_cmd, "feed", "--yes")
        == """\
[0]
Updated: .phlo/docker-compose.yml
Removed feed from phlo.yaml.
! This removes feed from phlo.yaml and stops feed. Data volumes are kept.
! Stopping feed...
> compose rm --stop --force feed
> compose up -d --no-deps db
name: shop

services:
  enabled:
  - db
  disabled:
  - feed
"""
    )


def test_what_runs_gets_its_old_settings_back(told: Shown, lake: SimpleNamespace) -> None:
    lake.failing = ("feed",)
    assert (
        told(add_cmd, "feed")
        == """\
[1]
Updated: phlo.yaml
Updated: .phlo/docker-compose.yml
Added services: feed

Starting newly-added services...
Putting the project back as it was...
! Error: feed did not start. This failed: compose up --quiet-pull -d --no-deps feed
! The project is as it was before.
> compose up --quiet-pull -d --no-deps feed
> compose rm --stop --force feed
> compose up -d --no-deps db
"""
    )


def test_nothing_to_add(told: Shown) -> None:
    assert (
        told(add_cmd, "--service", " , ")
        == """\
[1]
! Error: Specify a service name, --service, or --profile.
"""
    )


def test_wap_is_offered_with_a_catalogue(
    told: Shown, lake: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo.wap_offer.offered_by", lambda _root: "metrics")
    monkeypatch.setattr("phlo.wap_offer.WAP_OFFER", "Check first, then publish.")
    assert "\n\nCheck first, then publish.\n" in told(add_cmd, "metrics", "--no-start")
    assert "Check first" not in told(add_cmd, "charts", "--no-start")
