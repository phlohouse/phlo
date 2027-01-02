"""What `phlo services preflight` prints, and how a start waits for Observatory."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import click
import httpx
import pytest
import yaml

from phlo.cli.commands.services import preflight
from phlo.cli.commands.services.preflight import preflight_cmd, published_service_url
from phlo.config.project import clear_config_cache
from phlo.security.production_preflight import (
    ProductionReadinessCheckId,
    ProductionReadinessState,
)
from phlo.yaml_reader import load_yaml

Shown = Callable[..., str]

SETTINGS = """\
name: shop
authentication: {provider: static, static: {enabled: true, dev_mode: true}}
environments:
  sandbox: {dagster_location: shop, nessie_ref: main, compose_project: shop}
"""
COMPOSE = """\
services:
  phlo-api: {ports: ["127.0.0.1:4000:4000"]}
  observatory: {ports: ["127.0.0.1:3000:3000"]}
"""
POLICIES = """\
policies:
- action: admin.read
  effect: allow
  policy_id: read
  principal: {roles: [admin]}
  resource: {id_pattern: '*', type: admin}
"""


@pytest.fixture
def project(shown: Shown, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project set up for the local Observatory, with everything it needs."""
    for name in ("PHLO_ENVIRONMENT", "PHLO_AUTHZ_TOKEN", "PHLO_V1_ENVIRONMENTS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(preflight, "get_project_name", lambda: "shop")
    (tmp_path / "phlo.yaml").write_text(SETTINGS)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(COMPOSE)
    (tmp_path / "access").mkdir()
    (tmp_path / "access" / "roles.yaml").write_text("roles:\n  admin: {}\n")
    (tmp_path / "access" / "policies.yaml").write_text(POLICIES)
    return tmp_path


def test_a_project_ready_for_observatory(shown: Shown, project: Path) -> None:
    assert (
        shown(preflight_cmd, "--observatory-dev")
        == """\
[0]
  ✓ development_only: Use only a development deployment.
  ✓ ports_published: Publish the development UI/API ports (loopback only).
  ✓ provider_missing: Set up the local Observatory with phlo services init --observatory-dev (add --auth for sign-in).
  ✓ authorization_roles_missing: Provide valid access/roles.yaml.
  ✓ authorization_policies_missing: Provide valid access/policies.yaml.
  ✓ environment_mapping_missing: Configure deployed environments and default_environment in phlo.yaml.

This looks at the setup only, and not at whether the services answer.
"""
    )


def test_a_project_ready_for_observatory_as_json(shown: Shown, project: Path) -> None:
    assert (
        shown(preflight_cmd, "--observatory-dev", "--json", "--output", "report.json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.checks = [{"message": "Use only a development deployment.", "passed": true, "reason_code": "development_only"}, {"message": "Publish the development UI/API ports (loopback only).", "passed": true, "reason_code": "ports_published"}, {"message": "Set up the local Observatory with phlo services init --observatory-dev (add --auth for sign-in).", "passed": true, "reason_code": "provider_missing"}, {"message": "Provide valid access/roles.yaml.", "passed": true, "reason_code": "authorization_roles_missing"}, {"message": "Provide valid access/policies.yaml.", "passed": true, "reason_code": "authorization_policies_missing"}, {"message": "Configure deployed environments and default_environment in phlo.yaml.", "passed": true, "reason_code": "environment_mapping_missing"}]
data.live_dependencies_verified = false
data.passed = true
data.profile = "observatory-dev"
"""
    )
    kept = Path("report.json")
    assert kept.stat().st_mode & 0o777 == 0o600
    assert json.loads(kept.read_text())["passed"] is True


LOCAL_SIGN_IN = "authentication: {provider: jwt}\nservices:\n  dex: {enabled: true}\n"


def test_a_project_that_lacks_everything(shown: Shown, project: Path) -> None:
    Path("phlo.yaml").write_text("name: shop\n")
    Path(".phlo/docker-compose.yml").write_text("services: {}\n")
    Path("access/roles.yaml").write_text("roles: {}\n")
    Path("access/policies.yaml").write_text("policies: [1]\n")
    assert (
        shown(preflight_cmd, "--observatory-dev")
        == """\
[1]
  ✓ development_only: Use only a development deployment.
  ✗ ports_published: Publish the development UI/API ports (loopback only).
  ✗ provider_missing: Set up the local Observatory with phlo services init --observatory-dev (add --auth for sign-in).
  ✗ authorization_roles_missing: Provide valid access/roles.yaml.
  ✗ authorization_policies_missing: Provide valid access/policies.yaml.
  ✗ environment_mapping_missing: Configure deployed environments and default_environment in phlo.yaml.

This looks at the setup only, and not at whether the services answer.
"""
    )


def test_a_project_without_a_stack(shown: Shown, project: Path) -> None:
    Path(".phlo/docker-compose.yml").unlink()
    assert (
        shown(preflight_cmd, "--observatory-dev")
        == """\
[1]
! ✗ phlo services have not been initialized
!   Missing: .phlo/docker-compose.yml
!
!   phlo services init
"""
    )


@pytest.mark.parametrize(
    ("ports", "beyond"),
    [
        ("['127.0.0.1:4000:4000', '[::1]:4000:4000']", False),
        ("['4000:4000']", True),
        ("['0.0.0.0:4000:4000']", True),
        ("[{target: 4000}]", True),
    ],
)
@pytest.mark.parametrize("name", ["phlo-api", "observatory", "gateway"])
def test_ports_that_others_can_reach(
    shown: Shown, project: Path, name: str, ports: str, beyond: bool
) -> None:
    Path(".phlo/docker-compose.yml").write_text(f"services:\n  {name}: {{ports: {ports}}}\n")
    printed = shown(preflight_cmd, "--observatory-dev")
    said = "(warning: beyond loopback" if beyond else "(loopback only)."
    assert f"  ✓ ports_published: Publish the development UI/API ports {said}" in printed


@pytest.mark.parametrize(
    ("environment", "args", "fine"),
    [
        ("local", (), True),
        ("TEST", (), True),
        ("dev", (), True),
        ("staging", (), False),
        ("dev", ("--production",), False),
    ],
)
def test_only_for_development(
    shown: Shown, project: Path, environment: str, args: tuple[str, ...], fine: bool
) -> None:
    Path(".phlo/.env").write_text(f"PHLO_ENVIRONMENT={environment}\n")
    printed = shown(preflight_cmd, "--observatory-dev", *args)
    said = "[0]\n  ✓" if fine else "[1]\n  ✗"
    assert printed.startswith(f"{said} development_only: Use only a development deployment.\n")


@pytest.mark.parametrize(
    ("settings", "said"),
    [
        ("", "✗ development_only: Regulated mode needs sign-in."),
        (LOCAL_SIGN_IN, "✗ development_only: Regulated mode refuses dex (It has one account"),
        (
            LOCAL_SIGN_IN + "surfaces:\n  dex: {allow: true}\n",
            "✓ development_only: Use only a development deployment.",
        ),
    ],
)
def test_regulated_mode_and_the_local_sign_in(
    shown: Shown, project: Path, settings: str, said: str
) -> None:
    Path("phlo.yaml").write_text("name: shop\nregulated: true\n" + settings)
    assert f"  {said}" in shown(preflight_cmd, "--observatory-dev")


@pytest.mark.parametrize("where", ["variable", "file"])
def test_the_environment_turns_regulated_mode_on_and_off(
    shown: Shown, project: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    def asked(in_phlo_yaml: str, in_environment: str) -> bool:
        Path("phlo.yaml").write_text(f"name: shop\nregulated: {in_phlo_yaml}\n{LOCAL_SIGN_IN}")
        if where == "variable":
            monkeypatch.setenv("PHLO_REGULATED", in_environment)
        else:
            Path(".phlo/.env").write_text(f"PHLO_REGULATED={in_environment}\n")
        return "Regulated mode refuses dex" in shown(preflight_cmd, "--observatory-dev")

    assert asked("false", "true")
    assert not asked("true", "false")


def report(*checks: tuple[str, str, str]) -> SimpleNamespace:
    made = [
        SimpleNamespace(
            id=ProductionReadinessCheckId(name), state=ProductionReadinessState(state), message=text
        )
        for name, state, text in checks
    ]
    return SimpleNamespace(
        passed=all(check.state.value not in ("failed", "unavailable") for check in made),
        environment="production",
        stage="static_preflight",
        services=["db", "web"],
        checks=made,
        to_json=lambda: json.dumps({"checks": [check.id.value for check in made]}),
    )


FINE = (
    ("env.production", "passed", "production"),
    ("compose.non_dev", "passed", "WARNING: look at this"),
    ("authn.provider", "not_applicable", "no API"),
)


@pytest.fixture
def evaluated(project: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    state = SimpleNamespace(report=report(*FINE), asked=[])

    def run(*, plan: SimpleNamespace, project_root: Path, environment: str, live: bool) -> object:
        state.asked.append((environment, live, plan.service_names))
        return state.report

    monkeypatch.setattr(preflight, "run_production_readiness", run)
    monkeypatch.setattr(preflight, "discover_readiness_capabilities", lambda: None)
    return state


def test_ready_for_production(shown: Shown, evaluated: SimpleNamespace) -> None:
    assert (
        shown(preflight_cmd, "--production", "--live")
        == """\
[0]
Production readiness  passed
  Environment   production
  Stage         static preflight
  Services      db, web

  ✓ env.production: production
  ! compose.non_dev: look at this
  · authn.provider: no API  n/a
"""
    )
    assert (
        shown(preflight_cmd, "--output", "report.json")
        == """\
[0]
Production readiness  passed
  Environment   production
  Stage         static preflight
  Services      db, web

  ✓ env.production: production
  ! compose.non_dev: look at this
  · authn.provider: no API  n/a
"""
    )
    assert (
        shown(preflight_cmd, "--output", "report.json", "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.checks = ["env.production", "compose.non_dev", "authn.provider"]
"""
    )
    names = ["phlo-api", "observatory"]
    assert evaluated.asked == [
        ("production", True, names),
        ("dev", False, names),
        ("dev", False, names),
    ]


def test_not_ready_for_production(shown: Shown, evaluated: SimpleNamespace) -> None:
    evaluated.report = report(
        *FINE,
        ("backend.readiness", "failed", "no grants"),
        ("network.protected_ports", "unavailable", "unreadable"),
        ("audit.key_backend", "not_enabled", "opt-in"),
    )
    evaluated.report.services = []
    assert (
        shown(preflight_cmd)
        == """\
[1]
Production readiness  failed
  Environment   production
  Stage         static preflight
  Services      none

  ✓ env.production: production
  ! compose.non_dev: look at this
  · authn.provider: no API  n/a
  ✗ backend.readiness: no grants  failed
  ✗ network.protected_ports: unreadable  unavailable
  · audit.key_backend: opt-in  off

Checks marked off are hardening this project has not turned on; each is checked once it is on.
! ✗ production readiness failed; checks: backend.readiness, network.protected_ports
"""
    )
    assert (
        shown(preflight_cmd, "--output", "report.json")
        == """\
[1]
Production readiness  failed
  Environment   production
  Stage         static preflight
  Services      none

  ✓ env.production: production
  ! compose.non_dev: look at this
  · authn.provider: no API  n/a
  ✗ backend.readiness: no grants  failed
  ✗ network.protected_ports: unreadable  unavailable
  · audit.key_backend: opt-in  off

Checks marked off are hardening this project has not turned on; each is checked once it is on.
! ✗ production readiness failed; checks: backend.readiness, network.protected_ports (report written to report.json)
"""
    )
    assert (
        shown(preflight_cmd, "--json")
        == """\
[1]
errors = ["Readiness check failed: backend.readiness", "Readiness check failed: network.protected_ports"]
exit_code = 1
reason_code = "production_readiness_failed"
status = "error"
data.checks = ["env.production", "compose.non_dev", "authn.provider", "backend.readiness", "network.protected_ports", "audit.key_backend"]
"""
    )


def port(target: int, published: object, host_ip: str | None = "127.0.0.1") -> dict[str, object]:
    return {"target": target, "published": published, "host_ip": host_ip}


@pytest.mark.parametrize(
    ("ports", "found"),
    [
        ([port(4000, "4100")], ("http://127.0.0.1:4100", True)),
        ([port(4000, "4100", "::1")], ("http://[::1]:4100", True)),
        ([port(4000, "4100", "0.0.0.0")], ("http://127.0.0.1:4100", False)),
        ([port(4000, "4100", None)], ("http://127.0.0.1:4100", False)),
        ([port(9, "9"), port(4000, 4100)], ("http://127.0.0.1:4100", True)),
        ([], "Local UI/API ports must be published. Review Compose override layers."),
        ([port(9, "9")], "Local UI/API ports must have one explicit published port."),
        ([port(4000, "")], "Local UI/API ports must have one explicit published port."),
        ([{"target": 4000}], "Local UI/API ports must have one explicit published port."),
        (
            [port(4000, "1"), port(4000, "2")],
            "Local UI/API ports must have one explicit published port.",
        ),
    ],
)
def test_where_a_service_is_published(ports: list[dict[str, object]], found: object) -> None:
    assert where({"phlo-api": {"ports": ports}}) == found


@pytest.mark.parametrize(
    ("command", "found"),
    [
        (["--entrypoints.phlo-api-4000.address=:8400"], ("http://127.0.0.1:4100", True)),
        (["--entrypoints.other-4000.address=:8400"], None),
        ([], None),
        (None, None),
    ],
)
def test_where_the_gateway_publishes_a_service(command: list[str] | None, found: object) -> None:
    gateway = {"command": command, "ports": [port(8400, "4100"), port(8300, "3100")]}
    missing = "Local UI/API ports must be published. Review Compose override layers."
    services = {"gateway": gateway, "phlo-api": {"ports": [port(4000, "1")]}}
    assert where(services) == (found or missing)


def where(services: dict[str, object]) -> object:
    try:
        return published_service_url(services, "phlo-api", 4000)
    except click.ClickException as error:
        return error.message


READY = {"orchestration": [{"state": "ready"}], "problems": [{"state": "ready"}]}
ANSWERS = {
    "/api/v1/me": {"subject": "dev_user"},
    "/api/v1/environments": {"default_environment": "sandbox"},
    "/api/v1/readiness": {"env": "sandbox", "capabilities": READY},
    "/api/v1/overview": {"env": "sandbox"},
}
PAGE = "<title>Home · phlo</title>"


def looked(
    *,
    answers: dict[str, object] | None = None,
    status: dict[str, int] | None = None,
    page: str = PAGE,
    kind: str = "text/html; charset=utf-8",
    **options: object,
) -> object:
    """What one look at Observatory gives, and what it asked."""
    given = {**ANSWERS, **(answers or {})}

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        code = (status or {}).get(path, 200)
        if path in given:
            return httpx.Response(code, json=given[path])
        return httpx.Response(code, text=page, headers={"content-type": kind})

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        try:
            return preflight._observe_local_dashboard(
                client, "sandbox", "http://api", "http://ui", **{"development": True, **options}
            )
        except click.ClickException as error:
            return error.message.split(". ")[0]


REFUSED = "Local authentication or authorization failed"
ANOTHER = "The API identity or configured default differs from this local project"


@pytest.mark.parametrize(
    ("options", "found"),
    [
        ({}, READY),
        ({"status": {"/api/v1/overview": 401}}, REFUSED),
        ({"status": {"/api/v1/me": 403}}, REFUSED),
        ({"status": {"/api/v1/readiness": 503}}, None),
        ({"answers": {"/api/v1/me": {}}, "development": False}, ANOTHER),
        ({"answers": {"/api/v1/me": {"subject": "ann"}}}, ANOTHER),
        ({"answers": {"/api/v1/me": {"subject": "ann"}}, "development": False}, READY),
        ({"development": False, "subject": "ann"}, ANOTHER),
        ({"development": False, "subject": "dev_user"}, READY),
        ({"answers": {"/api/v1/environments": {"default_environment": "live"}}}, ANOTHER),
        ({"answers": {"/api/v1/readiness": {"env": "live", "capabilities": READY}}}, None),
        ({"answers": {"/api/v1/readiness": {"env": "sandbox"}}}, None),
        ({"answers": {"/api/v1/overview": {"env": "live"}}}, None),
        ({"status": {"/": 500}}, None),
        ({"kind": "text/plain"}, None),
        ({"page": "<title>Another program</title>"}, None),
    ],
)
def test_one_look_at_observatory(options: dict[str, object], found: object) -> None:
    assert looked(**options) == found


@pytest.mark.parametrize("missing", ["orchestration", "problems"])
@pytest.mark.parametrize("state", [[], [{"state": "ready"}, {"state": "down"}]])
def test_observatory_waits_for_each_part(missing: str, state: list[dict[str, str]]) -> None:
    readiness = {"env": "sandbox", "capabilities": {**READY, missing: state}}
    assert looked(answers={"/api/v1/readiness": readiness}) is None


@pytest.fixture
def waited(project: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A clock that goes on only while phlo waits, and the answers of each look."""
    state = SimpleNamespace(now=100.0, looks=[], seen=[])

    def look(client: httpx.Client, *args: object, **options: object) -> object:
        state.seen.append((client.headers.get("Authorization"), options["subject"]))
        found = state.looks.pop(0) if state.looks else None
        if isinstance(found, Exception):
            raise found
        return found

    def sleep(seconds: float) -> None:
        state.now += seconds

    monkeypatch.setattr(preflight, "_observe_local_dashboard", look)
    monkeypatch.setattr(preflight, "monotonic", lambda: state.now)
    monkeypatch.setattr(preflight, "sleep", sleep)
    return state


@click.command("wait")
def wait_cmd() -> None:
    """Wait as a start does."""
    preflight.wait_for_dashboard(
        Path.cwd() / ".phlo", "sandbox", "http://api", "http://ui", timeout=6
    )


def test_observatory_that_answers(shown: Shown, waited: SimpleNamespace) -> None:
    waited.looks = [None, httpx.ConnectError("starting"), READY]
    assert (
        shown(wait_cmd)
        == """\
[0]
  Open   http://ui
  Access   this machine only, no sign-in

  phlo authz --help   let other people in
"""
    )
    kept = json.loads(Path(".phlo/observatory-ready.json").read_text())
    assert kept.pop("observed_at")
    assert kept == {
        "schema_version": 1,
        "state": "ready",
        "verification_method": "development",
        "browser_login_verified": False,
        "env": "sandbox",
        "url": "http://ui/?env=sandbox",
        "capabilities": READY,
    }
    assert (waited.now, waited.seen) == (104.0, [(None, None)] * 3)


def test_observatory_that_does_not_answer(shown: Shown, waited: SimpleNamespace) -> None:
    assert (
        shown(wait_cmd)
        == """\
[1]
! Error: Observatory is not ready. Services and data have been preserved.
!
! Check the target mapping and /api/v1/readiness, and `phlo services logs`.
! A metadata schema step that needs writers stopped is applied by `phlo migrate database apply`; startup never applies one.
!
! Run: phlo services preflight --observatory-dev
"""
    )
    assert (waited.now, len(waited.seen)) == (106.0, 3)


def test_observatory_with_a_token(
    shown: Shown, waited: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    Path("phlo.yaml").write_text("name: shop\n")
    Path(".phlo/docker-compose.yml").write_text("services: {trino-preview: {}}\n")
    monkeypatch.setenv("PHLO_AUTHZ_TOKEN", "abc")
    waited.looks = [READY]
    assert (
        shown(wait_cmd)
        == """\
[0]
  Open   http://ui

  phlo authz --help   let other people in
"""
    )
    assert waited.seen == [("Bearer abc", None)]


def test_observatory_with_local_sign_in(
    shown: Shown, waited: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    Path("phlo.yaml").write_text(
        "name: shop\nauthentication: {provider: jwt}\nservices: {dex: {enabled: true}}\n"
    )
    monkeypatch.setattr(preflight, "local_access_token", lambda _values: "fresh")
    waited.looks = [READY]
    assert (
        shown(wait_cmd)
        == """\
[0]
  Open   http://ui
  Sign in   as admin@phlo.localhost

  phlo secrets get PHLO_SIGN_IN_PASSWORD   see the password

  phlo authz --help   let other people in
"""
    )
    assert waited.seen == [("Bearer fresh", preflight.local_subject())]


def test_observatory_that_refuses(shown: Shown, waited: SimpleNamespace) -> None:
    waited.looks = [click.ClickException("No.")]
    assert (
        shown(wait_cmd)
        == """\
[1]
! Error: No.
"""
    )


@pytest.mark.parametrize(("deadline", "left"), [(None, 10.0), (150.0, 50.0), (100.5, 1.0)])
def test_how_long_one_request_may_take(
    waited: SimpleNamespace, deadline: float | None, left: float
) -> None:
    assert preflight._time_left(deadline) == left


@click.command("report")
@click.option("--observatory/--nothing", default=True)
def report_cmd(observatory: bool) -> None:
    """Say how a start without a local identity went."""
    preflight.report_observatory_start(Path.cwd() / ".phlo", None, None, observatory)


def test_a_start_that_nobody_verified(shown: Shown, project: Path) -> None:
    assert (
        shown(report_cmd, "--nothing")
        == """\
[0]
"""
    )
    assert not Path(".phlo/observatory-ready.json").exists()
    assert (
        shown(report_cmd)
        == """\
[0]
  Not checked   whether people can sign in to Observatory: do so at your own address, and look at /api/v1/readiness
                with PHLO_AUTHZ_TOKEN set, the next start checks it by itself
"""
    )
    kept = json.loads(Path(".phlo/observatory-ready.json").read_text())
    assert kept.pop("observed_at")
    assert kept == {
        "schema_version": 1,
        "state": "verification_required",
        "browser_login_verified": False,
    }


ONBOARDING = """\
services:
  observatory: {}
  nessie: {}
  extra: {}
  late: {profiles: [watch]}
  mine: {profiles: [watch]}
"""


@pytest.fixture
def prepared(project: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., object]:
    """What a start names and waits for, given phlo.yaml and options."""
    optional = SimpleNamespace(enabled_by="late.on")
    monkeypatch.setattr(
        "phlo.plugins.discovery.services.ServiceDiscovery.discover",
        lambda _self: {
            "late": optional,
            "away": optional,
            "extra": SimpleNamespace(enabled_by=None),
        },
    )
    monkeypatch.setattr(preflight, "_loopback_observatory_urls", lambda name: ("api", f"ui {name}"))
    Path(".phlo/docker-compose.yml").write_text(ONBOARDING)

    def prepare(settings: str, **options: object) -> object:
        Path("phlo.yaml").write_text(settings)
        clear_config_cache()
        given = {
            "opt_in": False,
            "native": False,
            "profile": (),
            "service": (),
            "detach": True,
            "backend_name": None,
        }
        try:
            services, urls = preflight.prepare_observatory_start(
                project=load_yaml(settings), **{**given, **options}
            )
        except click.UsageError as error:
            return error.message.split(";")[0]
        return " ".join(services), urls

    return prepare


ON = "services: {observatory: {enabled: true}, enabled: [picked, nessie]}\n"
NAMED = "observatory nessie extra late"
URLS = ("sandbox", "api", "ui None")
CONTAINERS_ONLY = "Local Observatory onboarding uses detached containers"


@pytest.mark.parametrize(
    ("settings", "options", "found"),
    [
        ("name: shop\n", {}, ("", None)),
        ("name: shop\n", {"service": ("db",)}, ("db", None)),
        (ON, {}, (f"{NAMED} picked", None)),
        (ON.replace("true", "false"), {}, ("", None)),
        (ON.replace("enabled: [", "disabled: ["), {}, (NAMED, None)),
        (ON.replace("enabled: [picked, nessie]", "disabled: [phlo-api]"), {}, ("", None)),
        (ON, {"native": True}, ("", None)),
        (ON, {"service": ("db",)}, ("db", None)),
        (SETTINGS + ON, {"native": True}, ("", None)),
        (SETTINGS + ON, {"detach": False}, CONTAINERS_ONLY),
        (SETTINGS, {"opt_in": True, "native": True}, CONTAINERS_ONLY),
        (SETTINGS, {"opt_in": True, "service": ("db",)}, CONTAINERS_ONLY),
        (SETTINGS, {"opt_in": True, "profile": ("watch",)}, CONTAINERS_ONLY),
    ],
)
def test_what_a_start_names_for_observatory(
    prepared: Callable[..., object], settings: str, options: dict[str, object], found: object
) -> None:
    assert prepared(settings, **options) == found


def test_a_start_for_observatory_waits_for_it(
    prepared: Callable[..., object], monkeypatch: pytest.MonkeyPatch
) -> None:
    looked: list[object] = []
    monkeypatch.setattr(
        preflight, "_observatory_dev_preflight", lambda *given: looked.append(given)
    )
    assert prepared(SETTINGS + ON) == (f"{NAMED} picked", URLS)
    assert prepared(SETTINGS, opt_in=True, backend_name="podman") == (
        "observatory nessie extra",
        ("sandbox", "api", "ui podman"),
    )
    assert [given[1:] for given in looked] == [(False, False, None)] * 2
    Path(".phlo/.env").write_text("PHLO_ENVIRONMENT=staging\n")
    assert prepared(SETTINGS + ON) == (f"{NAMED} picked", None)
    monkeypatch.setenv("PHLO_AUTHZ_TOKEN", "abc")
    assert prepared(SETTINGS + ON) == (f"{NAMED} picked", URLS)
    Path(".phlo/.env").write_text("PHLO_ENVIRONMENT=production\n")
    assert prepared(SETTINGS + ON) == (f"{NAMED} picked", None)


@pytest.mark.parametrize(
    ("settings", "why"),
    [
        (
            SETTINGS + "  live: {dagster_location: b, nessie_ref: b, compose_project: b}\n",
            "Local onboarding requires one actual local target",
        ),
        (
            SETTINGS.replace("compose_project: shop", "compose_project: other"),
            "The local target compose_project must match this generated project",
        ),
    ],
)
def test_observatory_needs_one_local_target(
    prepared: Callable[..., object], monkeypatch: pytest.MonkeyPatch, settings: str, why: str
) -> None:
    monkeypatch.setattr(preflight, "_observatory_dev_preflight", lambda *_given: None)
    with pytest.raises(click.ClickException, match=why):
        prepared(settings, opt_in=True)


@pytest.mark.parametrize("host", ["127.0.0.1", "0.0.0.0"])
def test_where_the_pages_are(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    host: str,
) -> None:
    services = {
        "phlo-api": {"ports": [port(4000, "4100")]},
        "observatory": {"ports": [port(3000, "3100", host)]},
    }
    answer = SimpleNamespace(returncode=0, stdout=json.dumps({"services": services}))
    asked: list[list[str]] = []
    monkeypatch.setattr(preflight, "compose_base_cmd", lambda **given: [given["backend_name"]])
    monkeypatch.setattr(preflight, "run_command", lambda cmd, **_more: asked.append(cmd) or answer)
    kept = Path(".phlo/observatory-ready.json")
    kept.touch()
    urls = preflight._loopback_observatory_urls("podman")
    assert urls == ("http://127.0.0.1:4100", "http://127.0.0.1:3100")
    assert (asked, kept.exists()) == ([["podman", "config", "--format", "json"]], False)
    warning = "! observatory published beyond loopback: anyone who can reach this host on the network is signed in as the local dev user.\n"
    assert capsys.readouterr().err == ("" if host == "127.0.0.1" else warning)
    answer.returncode = 1
    with pytest.raises(click.ClickException, match="Cannot resolve generated Compose"):
        preflight._loopback_observatory_urls("podman")


@pytest.mark.parametrize("accepted", [True, False])
def test_a_regulated_stack_starts_once_its_local_sign_in_is_accepted(
    project: Path, accepted: bool
) -> None:
    """Its pages are on no port of the host, so there is nothing to wait for there."""
    settings = {
        "name": "shop",
        "regulated": True,
        "authentication": {"provider": "jwt"},
        "services": {name: {"enabled": True} for name in ("dex", "phlo-api", "observatory")},
        "surfaces": {"dex": {"allow": accepted}},
    }
    Path("phlo.yaml").write_text(yaml.safe_dump(settings))

    def start() -> tuple[tuple[str, ...], tuple[str, str, str] | None]:
        return preflight.prepare_observatory_start(
            project=settings,
            opt_in=False,
            native=False,
            profile=(),
            service=(),
            detach=True,
            backend_name=None,
        )

    if not accepted:
        with pytest.raises(click.ClickException, match="Regulated mode refuses dex"):
            start()
        return
    services, urls = start()
    assert {"dex", "gateway", "observatory"} <= set(services)
    assert urls is None
