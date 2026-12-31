"""What `phlo services start` says, asks of Compose, and writes in the project."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

from phlo.cli.commands import helper
from phlo.cli.commands.services import preflight, processes, start
from phlo.cli.commands.services.start import start_cmd
from phlo.infrastructure.container_backend import (
    ALLOW_COMPOSE_LAYERS_ENV,
    ContainerInfo,
    ContainerRuntimeUnavailable,
    ServiceStatus,
)
from phlo.plugins.compose import native as native_processes
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.runs import recorder
from phlo.security import production_preflight
from phlo.security.production_preflight import ProductionReadinessState

Shown = Callable[..., str]

COMPOSE = """\
services:
  db:
    healthcheck: {test: [CMD, "true"]}
    volumes: [./data:/data, "${ELSEWHERE}:/more", {type: bind, source: ./logs, target: /logs}]
  db-setup: {restart: "no", depends_on: {db: {condition: service_healthy}}}
  web:
    ports: ["${WEB_PORT:-3999}:3000"]
    depends_on: {db: {condition: service_healthy}, load: {condition: service_completed_successfully}}
  load: {}
  charts: {profiles: [watch], depends_on: {db: {condition: service_started}}}
  metrics: {profiles: [watch]}
"""
KNOWN = [
    ServiceDefinition(
        name="db",
        description="The database",
        default=True,
        env_vars={"DB_PASSWORD": {"secret": True, "description": "Its password"}},
    ),
    ServiceDefinition(
        name="web", description="The pages", env_vars={"WEB_PORT": {"default": 3999}}
    ),
    ServiceDefinition(name="charts", description="Pictures", profile="watch"),
    ServiceDefinition(name="metrics", description="Numbers", profile="watch"),
    ServiceDefinition(name="empty", description="Not in this project", profile="none"),
]


@pytest.fixture
def stack(shown: Shown, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A project that is set up, and an engine that does what it is asked."""
    state = SimpleNamespace(
        did=[], code=0, taken=(), up=[], runtime=None, statuses={}, now=0.0, error=None
    )

    def base(
        *, profiles: tuple[str, ...] = (), backend_name: str | None = None, **_more: object
    ) -> list[str]:
        return [backend_name or "docker", *(part for name in profiles for part in ("+", name))]

    def run(cmd: list[str], **_options: object) -> SimpleNamespace:
        state.did.append(" ".join(cmd))
        if state.error:
            raise state.error
        return SimpleNamespace(returncode=state.code)

    def statuses(_project: str, *, deadline: float) -> list[ServiceStatus]:
        good = {
            "db": ServiceStatus("db", "running", "healthy"),
            "db-setup": ServiceStatus("db-setup", "exited", None, 0),
            "load": ServiceStatus("load", "exited", None, 0),
            **{name: ServiceStatus(name, "running", None) for name in ("web", "charts", "metrics")},
            **state.statuses,
        }
        return [status for status in good.values() if status]

    def containers(_project: str) -> list[ContainerInfo]:
        if state.runtime:
            raise state.runtime
        return [ContainerInfo(name, name, "running", {}, "") for name in state.up]

    def sleep(seconds: float) -> None:
        state.now += seconds

    def event(when: str, names: list[str], **more: object) -> None:
        state.did.append(f"{when} {' '.join(sorted(names))} {more.get('status', '')}".rstrip())

    def discover(discovery: ServiceDiscovery, refresh: bool = False) -> dict[str, object]:
        discovery._services = {service.name: service for service in KNOWN}
        return discovery._services

    engine = SimpleNamespace(
        name="docker", project_service_statuses=statuses, list_project_containers=containers
    )
    for name in ("PHLO_ENVIRONMENT", "WEB_PORT", "DB_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ServiceDiscovery, "discover", discover)
    monkeypatch.setattr(start, "compose_base_cmd", base)
    monkeypatch.setattr(start, "run_command", run)
    monkeypatch.setattr(start, "get_project_name", lambda: "shop")
    monkeypatch.setattr(start, "select_project_container_backend", lambda **_options: engine)
    monkeypatch.setattr(start, "require_container_backend", lambda _name: None)
    monkeypatch.setattr(start, "_repair_host_overrides", lambda *_args: None)
    monkeypatch.setattr(start, "_is_host_port_available", lambda port: port not in state.taken)
    monkeypatch.setattr(start, "_emit_service_lifecycle_events", event)
    monkeypatch.setattr(
        start,
        "_run_service_hooks",
        lambda when, names, **_more: state.did.append(f"hooks {when} {' '.join(names)}".rstrip()),
    )
    monkeypatch.setattr(start, "_readiness_monotonic", lambda: state.now)
    monkeypatch.setattr(start, "_readiness_sleep", sleep)
    monkeypatch.setattr(processes, "running", lambda _root: [])
    monkeypatch.setattr(recorder, "ensure_running", lambda: None)
    monkeypatch.setattr(
        helper,
        "start_with_services",
        lambda _root, names: state.did.append(f"helper beside {' '.join(sorted(names))}".rstrip()),
    )
    folder = tmp_path / ".phlo"
    (folder / "secrets").mkdir(parents=True)
    (folder / "docker-compose.yml").write_text(COMPOSE)
    (folder / "secrets" / ".env").write_text("DB_PASSWORD=known\n")
    return state


@pytest.fixture
def told(shown: Shown, stack: SimpleNamespace) -> Shown:
    """All that a start printed, then what it did."""

    def run(*args: str) -> str:
        stack.did.clear()
        return shown(start_cmd, *args) + "".join(f"> {one}\n" for one in stack.did)

    return run


def test_start(told: Shown) -> None:
    assert (
        told()
        == """\
[0]
Starting the project's services
  ✓ db
  ✓ db-setup
  ✓ load
  ✓ web

✓ The project's services are running

  Services   db, db-setup, load, web

  phlo services status   see how each one is
  phlo services stop     stop them again
> pre_start db db-setup load web
> docker up -d
> post_start db db-setup load web success
> hooks post_start db db-setup load web
> helper beside db db-setup load web
"""
    )
    assert Path(".phlo/data").is_dir() and Path(".phlo/logs").is_dir()


def test_start_as_json(told: Shown) -> None:
    assert (
        told("--json", "web")
        == """\
[0]
✓ web is running

  phlo services status   see how each one is
  phlo services stop     stop them again
{
  "data": {
    "native": false,
    "profiles": [],
    "project": "shop",
    "services": [
      "web"
    ]
  },
  "errors": [],
  "next_steps": [],
  "reason_code": null,
  "schema_version": 1,
  "status": "success",
  "warnings": []
}
> pre_start db db-setup load web
> docker up -d db load db-setup web
> post_start db db-setup load web success
> hooks post_start db db-setup load web
> helper beside db db-setup load web
"""
    )


def test_start_some(told: Shown) -> None:
    assert (
        told("web")
        == """\
[0]
Starting web
  ✓ db
  ✓ db-setup
  ✓ load
  ✓ web

✓ web is running

  phlo services status   see how each one is
  phlo services stop     stop them again
> pre_start db db-setup load web
> docker up -d db load db-setup web
> post_start db db-setup load web success
> hooks post_start db db-setup load web
> helper beside db db-setup load web
"""
    )
    assert (
        told("--service", "load, charts", "--backend", "podman", "--build")
        == """\
[0]
Starting load and charts
  ✓ charts
  ✓ db
  ✓ db-setup
  ✓ load

✓ load and charts are running

  phlo services status   see how each one is
  phlo services stop     stop them again
> pre_start charts db db-setup load
> podman up -d --build load db charts db-setup
> post_start charts db db-setup load success
> hooks post_start charts db db-setup load
> helper beside charts db db-setup load
"""
    )


def test_start_a_profile(told: Shown) -> None:
    assert (
        told("--profile", "watch", "--no-detach")
        == """\
[0]
✓ charts and metrics are running

  phlo services status   see how each one is
  phlo services stop     stop them again
> pre_start charts db db-setup metrics
> docker + watch up db metrics charts db-setup
> post_start charts db db-setup metrics success
> hooks post_start charts db db-setup metrics
> helper beside charts db db-setup metrics
"""
    )
    Path("phlo.yaml").write_text("services: {disabled: [charts]}\n")
    assert (
        told("--profile", "watch")
        == """\
[0]
Starting watch
  ✓ metrics

✓ metrics is running

  phlo services status   see how each one is
  phlo services stop     stop them again
> pre_start metrics
> docker + watch up -d metrics
> post_start metrics success
> hooks post_start metrics
> helper beside metrics
"""
    )


def test_start_with_a_service_of_a_profile(told: Shown) -> None:
    Path("phlo.yaml").write_text("services: {enabled: [charts]}\n")
    assert (
        told()
        == """\
[0]
Starting the project's services
  ✓ charts
  ✓ db
  ✓ db-setup
  ✓ load
  ✓ web

✓ The project's services are running

  Services   charts, db, db-setup, load, web

  phlo services status   see how each one is
  phlo services stop     stop them again
> pre_start charts db db-setup load web
> docker + watch up -d db load charts db-setup web
> post_start charts db db-setup load web success
> hooks post_start charts db db-setup load web
> helper beside charts db db-setup load web
"""
    )


def test_start_nothing_known(told: Shown) -> None:
    Path("phlo.yaml").write_text("services: {enabled: [gone, lost]}\n")
    assert (
        told("nobody", "web")
        == """\
[1]
Starting nobody and web
! Error: Unknown service name(s): nobody. Not present in generated Compose; check your service selection and regenerate it.
!
! Run: phlo services init --force
"""
    )
    assert (
        told("gone,lost")
        == """\
[1]
Starting gone and lost
! Error: phlo.yaml enables gone, lost, which no installed package provides any more. Remove it, or install the package that provides it.
!
! Run: phlo services remove gone --yes && phlo services remove lost --yes
"""
    )
    assert (
        told("--profile", "nobody")
        == """\
[1]
Starting nobody
! Error: Invalid profile: nobody. Valid profile options: none, watch
"""
    )
    assert (
        told("--profile", "none")
        == """\
[1]
Starting none
! Error: Unknown service name(s): empty. Not present in generated Compose; check your service selection and regenerate it.
!
! Run: phlo services init --force
"""
    )


def test_start_without_a_stack(told: Shown) -> None:
    Path(".phlo/docker-compose.yml").unlink()
    assert (
        told()
        == """\
[1]
Starting the project's services
! Error: phlo services have not been initialized
!
! Missing: .phlo/docker-compose.yml
!
! Run: phlo services init
"""
    )


def test_start_with_an_empty_stack(told: Shown) -> None:
    Path(".phlo/docker-compose.yml").write_text("services: {}\n")
    assert (
        told()
        == """\
[0]
Starting the project's services
No services selected to start.

"""
    )


def test_start_with_a_port_that_another_program_uses(told: Shown, stack: SimpleNamespace) -> None:
    stack.taken = (3999,)
    assert (
        told()
        == """\
[1]
Starting the project's services
! Error: host port already in use before starting services: web -> 3999. Stop the process using the port or set another one under env: in phlo.yaml.
> pre_start db db-setup load web
"""
    )
    stack.up = ["web"]
    assert (
        told("load")
        == """\
[0]
Starting load
  ✓ load

✓ load is running

  phlo services status   see how each one is
  phlo services stop     stop them again
> pre_start load
> docker up -d load
> post_start load success
> hooks post_start load
> helper beside load
"""
    )
    assert told("web").startswith("[0]\n")


def test_start_with_a_port_that_is_no_number(told: Shown) -> None:
    Path("phlo.yaml").write_text("env: {WEB_PORT: high}\n")
    assert (
        told()
        == """\
[1]
Starting the project's services
! Error: invalid host port value before starting services: web -> high (WEB_PORT). Set a numeric TCP port under env: in phlo.yaml.
> pre_start db db-setup load web
"""
    )


def test_start_when_the_engine_does_not_answer(told: Shown, stack: SimpleNamespace) -> None:
    stack.runtime = ContainerRuntimeUnavailable("Docker is not running.")
    assert (
        told()
        == """\
[1]
Starting the project's services
! Error: Docker is not running.
> pre_start db db-setup load web
"""
    )


def test_start_that_compose_refuses(told: Shown, stack: SimpleNamespace) -> None:
    stack.code = 17
    assert (
        told("web")
        == """\
[1]
Starting web
  ✗ Start the services
!
! Error: docker could not start the services (exit code 17)
! Add --verbose to see its command and all that it prints.
> pre_start db db-setup load web
> docker up -d db load db-setup web
> post_start db db-setup load web failure
"""
    )


def test_start_without_the_engine(told: Shown, stack: SimpleNamespace) -> None:
    stack.error = FileNotFoundError("docker")
    assert (
        told("load")
        == """\
[1]
Starting load
  ✗ Start the services
!
! Error: container backend command not found. Install or configure the selected backend.
> pre_start load
> docker up -d load
"""
    )
    stack.error = PermissionError("not yours")
    assert (
        told("load")
        == """\
[1]
Starting load
  ✗ Start the services
!
! Error: container compose failed unexpectedly: not yours
> pre_start load
> docker up -d load
"""
    )


def test_start_that_does_not_get_ready(told: Shown, stack: SimpleNamespace) -> None:
    stack.statuses = {
        "db": ServiceStatus("db", "running", "starting"),
        "load": ServiceStatus("load", "exited", None, 3),
        "web": None,
    }
    assert (
        told()
        == """\
[1]
Starting the project's services
  ✓ db-setup
  ✗ Wait until they answer   Waiting for db, load, web
!
! Error: services did not become ready within 60s: db (state=running, health=starting), load (state=exited, exit_code=3), web (not created). Containers were left running for inspection; `phlo services logs <service>` shows why a service is not ready. On a slow machine, allow longer with `phlo services start --ready-timeout 600`.
!
! Run: phlo services list
> pre_start db db-setup load web
> docker up -d
> helper beside db db-setup load web
"""
    )
    assert stack.now == 60
    assert (
        told("--ready-timeout", "400", "db")
        == """\
[1]
Starting db
  ✓ db-setup
  ✗ Wait until they answer   Waiting for db
!
! Error: services did not become ready within 400s: db (state=running, health=starting). Containers were left running for inspection; `phlo services logs <service>` shows why a service is not ready. On a slow machine, allow longer with `phlo services start --ready-timeout 800`.
!
! Run: phlo services list
> pre_start db db-setup
> docker up -d db db-setup
> helper beside db db-setup
"""
    )
    assert stack.now == 460


def test_start_makes_the_passwords_that_are_missing(told: Shown) -> None:
    secrets = Path(".phlo/secrets/.env")
    for before in ("OTHER=1", "DB_PASSWORD=\nOTHER=1\n"):
        secrets.write_text(before)
        assert "  Credentials   made DB_PASSWORD in .phlo/secrets/.env\n" in told("load")
        lines = secrets.read_text().splitlines()
        assert "OTHER=1" in lines and "DB_PASSWORD=" not in lines
        assert sum(line.startswith("DB_PASSWORD=") for line in lines) == 1
        assert secrets.stat().st_mode & 0o777 == 0o600
        assert "Generated" not in told("load")


@pytest.mark.parametrize(
    ("entry", "job", "checked", "ready"),
    [
        (("running", None, None), False, False, True),
        (("running", None, None), False, True, False),
        (("running", "healthy", None), False, True, True),
        (("running", "healthy", None), False, False, True),
        (("running", "starting", None), False, False, False),
        (("exited", None, 0), False, False, False),
        (("exited", None, 0), True, False, True),
        (("exited", None, 1), True, False, False),
        (("running", None, 0), True, False, False),
    ],
)
def test_when_a_service_is_ready(
    entry: tuple[str, str | None, int | None], job: bool, checked: bool, ready: bool
) -> None:
    status = ServiceStatus("one", *entry)
    assert start._is_ready([status], is_job=job, has_healthcheck=checked) is ready
    assert start._is_ready([], is_job=job, has_healthcheck=checked) is False
    other = ServiceStatus("one", "dead", None)
    assert start._is_ready([status, other], is_job=job, has_healthcheck=checked) is False


def test_how_states_are_told() -> None:
    told = start._format_service_statuses(
        ["web", "db", "none"],
        [
            ServiceStatus("web", "exited", None, 0),
            ServiceStatus("web", "running", "starting"),
            ServiceStatus("db", "", None),
        ],
    )
    assert told == (
        "db (state=unknown), none (not created), "
        "web (state=exited, exit_code=0), web (state=running, health=starting)"
    )


def test_what_counts_as_a_job(tmp_path: Path) -> None:
    file = tmp_path / "docker-compose.yml"
    file.write_text(
        COMPOSE + "  off: {healthcheck: {disable: true}}\n  a-setup: {restart: always}\n  bad: 1\n"
    )
    names = ["db", "db-setup", "web", "load", "off", "a-setup", "bad", "none"]
    assert start._declared_completed_successfully_services(file, names) == {"db-setup", "load"}
    assert start._declared_completed_successfully_services(file, ["web"]) == set()
    assert start._declared_healthcheck_services(file, names) == {"db"}


def graph(**needs: str) -> list[ServiceDefinition]:
    return [
        ServiceDefinition(name=name, description=name, depends_on=others.split())
        for name, others in needs.items()
    ]


@pytest.mark.parametrize(
    ("names", "up", "own", "started", "native"),
    [
        ([], [], [], "db api web tool", ""),
        (["web"], [], ["api"], "db api web tool", "api"),
        (["web"], ["api"], ["api"], "web tool", ""),
        (["api"], ["api"], ["api"], "db api tool", "api"),
        (["tool"], ["api", "db"], ["api", "db"], "tool", ""),
        (["nobody"], ["tool"], [], "db api web", ""),
    ],
)
def test_what_starts_beside_processes(
    monkeypatch: pytest.MonkeyPatch,
    names: list[str],
    up: list[str],
    own: list[str],
    started: str,
    native: str,
) -> None:
    monkeypatch.setattr(processes, "running", lambda _root: up)
    monkeypatch.setattr(processes, "own", lambda _root: own)
    services = graph(db="", api="db", web="api", tool="")
    chosen, as_processes = start._beside_processes(names, services)
    assert (" ".join(one.name for one in chosen), as_processes) == (started, set(native.split()))


def test_what_containers_need_stays_in_containers() -> None:
    services = graph(db="", api="db", web="api", tool="db")
    assert start._needed_in_containers(services, {"db", "api", "tool"}) == {"db", "api"}
    assert start._needed_in_containers(services, {"web", "tool"}) == set()
    assert start._needed_in_containers(services, {"db", "api", "web", "tool"}) == set()


@pytest.fixture
def native(stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The pages can run as a process, which the test says how it goes."""
    stack.followed = False
    stack.stops = ()

    def begin(services: list[ServiceDefinition], *given: object, **options: object) -> bool:
        _project, _request, alone, detach, stop = given
        names = " ".join(service.name for service in services)
        stack.did.append(f"process {names} {alone=} {detach=} {options['ready_timeout']=}")
        stop(set(stack.stops))
        return stack.followed

    monkeypatch.setattr(start, "_start_native_processes", begin)
    monkeypatch.setattr(
        native_processes.NativeProcessManager,
        "can_run_dev",
        lambda _manager, service: service.name in stack.can,
    )
    stack.can = {"web"}
    return stack


def test_start_with_processes(told: Shown, native: SimpleNamespace) -> None:
    assert (
        told("--native", "--ready-timeout", "5")
        == """\
[0]
Starting the project's services
  ✓ db
  ✓ db-setup
  ✓ load

✓ The project's services are running

  Services   db, db-setup, load

  phlo services status   see how each one is
  phlo services stop     stop them again
> pre_start db db-setup load
> docker up -d --no-deps db load db-setup
> helper beside web
> process web alone=False detach=True options['ready_timeout']=5.0
> post_start db db-setup load success
> hooks post_start db db-setup load
> helper beside db db-setup load
"""
    )
    native.followed, native.stops = True, ("load", "db")
    assert (
        told("--native", "--no-detach", "web")
        == """\
[0]
✓ web is running

  phlo services status   see how each one is
  phlo services stop     stop them again
> pre_start db db-setup load
> docker up --no-deps db load db-setup
> helper beside web
> process web alone=False detach=False options['ready_timeout']=None
> docker stop db load
"""
    )


def test_start_only_a_process(told: Shown, native: SimpleNamespace) -> None:
    native.can = {"metrics"}
    assert (
        told("--native", "metrics", "--build")
        == """\
[0]
Starting metrics

✓ metrics is running

  phlo services status   see how each one is
  phlo services stop     stop them again
! ! --build ignored when starting native-only services.
> helper beside metrics
> process metrics alone=True detach=True options['ready_timeout']=None
> post_start  success
> hooks post_start
> helper beside
"""
    )
    native.can = set()
    assert (
        told("--native", "metrics")
        == """\
[0]
Starting metrics
  ✓ metrics

✓ metrics is running

  phlo services status   see how each one is
  phlo services stop     stop them again
! ! No service of this project can run as a process, so all start in Docker.
> pre_start metrics
> docker up -d metrics
> post_start metrics success
> hooks post_start metrics
> helper beside metrics
"""
    )


def test_start_in_production(
    told: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def check(name: str, state: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=SimpleNamespace(value=name),
            state=ProductionReadinessState(state),
            message=f"{name} is {state}",
        )

    report = SimpleNamespace(
        passed=False,
        environment="production",
        stage="static_preflight",
        services=["load"],
        checks=[check("one", "passed"), check("two", "failed"), check("three", "unavailable")],
    )
    monkeypatch.setattr(preflight, "discover_readiness_capabilities", lambda: None)
    monkeypatch.setattr(production_preflight, "run_production_readiness", lambda **_given: report)
    monkeypatch.setenv("PHLO_ENVIRONMENT", "production")
    assert (
        told("load")
        == """\
[1]
Starting load
! Error: production readiness failed; checks: two, three. Pass --allow-unready-production to start anyway.
! two: two is failed
! three: three is unavailable
> pre_start load
"""
    )
    assert (
        told("load", "--allow-unready-production")
        == """\
[0]
Starting load
  ✓ load

✓ load is running

  phlo services status   see how each one is
  phlo services stop     stop them again
! ! Starting production although the readiness checks failed (--allow-unready-production). Missing or unverified:
!   two: two is failed
!   three: three is unavailable
> pre_start load
> docker up -d load
> post_start load success
> hooks post_start load
> helper beside load
"""
    )
    monkeypatch.setenv("PHLO_ALLOW_UNREADY_PRODUCTION", " Yes ")
    assert told("load").startswith("[0]\n")
    monkeypatch.setenv("PHLO_ALLOW_UNREADY_PRODUCTION", "no")
    assert told("load").startswith("[1]\n")
    report.passed = True
    assert "WARNING" not in told("load")


def test_a_choice_for_compose_layers_lasts_for_the_run(
    told: Shown, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ALLOW_COMPOSE_LAYERS_ENV, "")
    told("load")
    assert os.environ[ALLOW_COMPOSE_LAYERS_ENV] == ""
    told("load", "--allow-compose-layers")
    assert os.environ[ALLOW_COMPOSE_LAYERS_ENV] == "true"


def test_only_folders_in_the_project_are_made(tmp_path: Path) -> None:
    folder = tmp_path / "shop" / ".phlo"
    (folder / "overrides").mkdir(parents=True)
    (folder / "docker-compose.yml").write_text(
        "services:\n  odd: 1\n  a:\n    volumes:\n"
        "    - named:/x\n    - ${HOME}/y:/y\n    - ../../outside:/z\n    - ./deep/er:/d:ro\n"
        "    - {type: volume, source: ./no}\n    - {type: bind, source: ../in}\n"
    )
    (folder / "overrides" / "broken.yaml").write_text("[")
    (folder / "overrides" / "mine.yaml").write_text("services: {a: {volumes: [./late:/l]}}\n")
    start._create_bind_mount_sources(folder)
    start._create_bind_mount_sources(folder)
    made = {str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_dir()}
    assert made == {
        "shop",
        "shop/in",
        "shop/.phlo",
        "shop/.phlo/overrides",
        "shop/.phlo/deep",
        "shop/.phlo/deep/er",
        "shop/.phlo/late",
    }
