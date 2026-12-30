"""What adding or removing a service changes is known beforehand, and undone when it fails."""

from __future__ import annotations

import json
from subprocess import CompletedProcess, TimeoutExpired
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands.services import add as add_module
from phlo.cli.commands.services import change_plan, first_start, project_before, running
from phlo.cli.commands.services import remove as remove_module
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.plugins.discovery import ServiceDefinition
from phlo.plugins.discovery.tool_card import ToolCard
from tests.support import FakeDiscovery

if TYPE_CHECKING:
    from pathlib import Path

    import click


def _service(name: str, **parts: object) -> ServiceDefinition:
    parts = {"description": f"What {name} does", "image": f"{name}:1", **parts}
    return ServiceDefinition(name=name, **parts)


_CARD = ToolCard(title="Charts", does="Draw charts.", group="look")
SERVICES = {
    service.name: service
    for service in (
        _service("postgres", default=True),
        _service("engine", default=True, depends_on=["postgres"]),
        _service("charts-setup", compose={"restart": "no"}, depends_on=["postgres"]),
        _service("charts-proxy"),
        _service(
            "charts",
            tool=_CARD,
            depends_on=["engine", "charts-setup", "charts-proxy"],
            env_vars={"CHARTS_PASSWORD": {"secret": True, "generate": True}},
            compose={"ports": ["18088:80"]},
        ),
        _service("vault", tls={"certificate": True}),
        _service("reports", tool=_CARD, depends_on=["charts"]),
        _service("sign-in", tool=_CARD, env_vars={"SIGN_IN_ISSUER": {"description": "Who"}}),
    )
}


class Discovery(FakeDiscovery):
    def __init__(self) -> None:
        super().__init__(SERVICES, default_names=("postgres", "engine"))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A lakehouse in which postgres and the engine run."""
    (tmp_path / "phlo.yaml").write_text("# Ours\nname: shop\nservices:\n  enabled: []\n")
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / ".gitignore").write_text(SHARED_LAYOUT_MARKER)
    monkeypatch.chdir(tmp_path)
    for module in (add_module, remove_module):
        monkeypatch.setattr(module, "ServiceDiscovery", Discovery)
        monkeypatch.setattr(module, "running_services", lambda *_args: ["postgres", "engine"])
    monkeypatch.setattr(change_plan, "_is_host_port_available", lambda _port: True)
    return tmp_path


def _files(root: Path) -> dict[str, bytes]:
    """Every file but the log of commands, which a refused command is in too."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and path.parent.name != "audit"
    }


def _check(command: click.Command, name: str) -> dict:
    result = CliRunner().invoke(command, [name, "--check", "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def _names(parts: list[dict]) -> list[str]:
    return [part["name"] for part in parts]


def test_a_check_says_what_adding_changes_and_changes_nothing(project: Path) -> None:
    before = _files(project)
    change = _check(add_module.add_cmd, "charts")

    # What runs already is not started again.
    assert _names(change["starts"]) == ["charts", "charts-proxy"]
    assert _names(change["prepares"]) == ["charts-setup"]
    assert change["stops"] == change["packages"] == change["taken_ports"] == []
    assert change["passwords"] == ["CHARTS_PASSWORD"]
    [settings] = change["settings"]
    assert settings["path"] == "phlo.yaml" and "charts" in settings["after"]
    assert settings["after"].startswith("# Ours\n")
    assert _files(project) == before


def test_a_check_of_a_locked_project_with_tls_writes_no_build_inputs_or_certificates(
    project: Path,
) -> None:
    (project / "phlo.yaml").write_text(
        "name: shop\ntls: {enabled: true}\nservices:\n  enabled: []\n"
    )
    (project / "pyproject.toml").write_text("[project]\nname = 'shop'\n")
    (project / "uv.lock").write_text("version = 1\n")
    before = _files(project)
    assert _names(_check(add_module.add_cmd, "vault")["starts"]) == ["vault"]
    assert _files(project) == before


def test_adding_writes_the_build_inputs_and_certificates_and_undoing_takes_them_away(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "phlo.yaml").write_text(
        "name: shop\ntls: {enabled: true}\nservices:\n  enabled: []\n"
    )
    (project / "pyproject.toml").write_text("[project]\nname = 'shop'\n")
    (project / "uv.lock").write_text("version = 1\n")
    before = _files(project)
    written: set[str] = set()

    def not_started(*_args: object, **_kwargs: object) -> None:
        written.update(_files(project))
        raise first_start.NotStarted("no disk")

    monkeypatch.setattr(add_module, "start_new", not_started)
    monkeypatch.setattr(running, "run_compose", lambda cmd, **_: CompletedProcess(cmd, 0, "", ""))

    assert CliRunner().invoke(add_module.add_cmd, ["vault"]).exit_code == 1
    assert {".phlo/uv.lock", ".phlo/certs/vault/server.key", ".phlo/certs/ca.key"} <= written
    assert _files(project) == before


def test_containers_nobody_could_look_at_in_time_are_not_called_broken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def too_slow(*_args: object, **_kwargs: object) -> list[object]:
        raise TimeoutExpired("docker", 30)

    backend = SimpleNamespace(name="docker", project_service_statuses=too_slow)
    monkeypatch.setattr(running, "select_project_container_backend", lambda: backend)
    assert running.broken_among("shop", ["charts"]) == []


def test_a_check_in_words_names_what_changes(project: Path) -> None:
    said = CliRunner().invoke(add_module.add_cmd, ["charts", "--check"]).output
    assert "Starts: charts, charts-proxy" in said and "Nothing was changed." in said


def test_a_setting_only_a_person_knows_is_asked_for(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SIGN_IN_ISSUER", raising=False)
    [need] = _check(add_module.add_cmd, "sign-in")["needs"]
    assert need == {"service": "sign-in", "setting": "SIGN_IN_ISSUER", "description": "Who"}


def test_a_port_another_program_uses_stops_the_change_before_it_starts(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(change_plan, "_is_host_port_available", lambda port: port != 18088)
    before = _files(project)
    assert _check(add_module.add_cmd, "charts")["taken_ports"] == [
        {"service": "charts", "port": 18088}
    ]

    refused = CliRunner().invoke(add_module.add_cmd, ["charts"])

    assert refused.exit_code == 1
    assert "charts needs port 18088" in refused.output and "Nothing was changed" in refused.output
    assert _files(project) == before


def test_a_service_that_does_not_start_leaves_no_trace(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []
    removed: list[list[str]] = []
    volumes = iter([{"shop_data"}, {"shop_data", "shop_charts"}])

    def compose(cmd: list[str], **_kwargs: object) -> CompletedProcess[str]:
        commands.append(cmd)
        return CompletedProcess(cmd, 0, "", "")

    def engine(cmd: list[str], **_kwargs: object) -> CompletedProcess[str]:
        listed = "\n".join(next(volumes)) if "ls" in cmd else ""
        removed.append(cmd)
        return CompletedProcess(cmd, 0, listed, "")

    class Never:
        def wait_healthy(self, names: list[str], _timeout: float) -> list[str]:
            return names

    monkeypatch.setattr(first_start, "run_compose", compose)
    monkeypatch.setattr(running, "run_compose", engine)
    monkeypatch.setattr(first_start, "_stack", Never)
    monkeypatch.setattr(first_start, "broken_among", lambda *_args: ["charts"])
    monkeypatch.setattr(first_start, "_why_broken", lambda _names: "charts did not start: no disk")
    before = _files(project)

    failed = CliRunner().invoke(add_module.add_cmd, ["charts"])

    assert failed.exit_code == 1
    assert "no disk" in failed.output and "The project is as it was before." in failed.output
    assert _files(project) == before
    [up] = commands
    assert up[-4:] == ["--no-deps", "charts-setup", "charts", "charts-proxy"]
    [containers] = [cmd for cmd in removed if "--stop" in cmd]
    assert containers[-3:] == ["charts-setup", "charts", "charts-proxy"]
    # Its data would have the password that the project no longer knows.
    [gone] = [cmd for cmd in removed if "volume" in cmd and "rm" in cmd]
    assert gone[-1] == "shop_charts" and "shop_data" not in gone


def test_a_tool_leaves_with_what_needs_it_and_what_only_it_needed(project: Path) -> None:
    (project / "phlo.yaml").write_text("services:\n  enabled: [charts, reports]\n")
    rendered = change_plan.plan_stack(
        Discovery(), {"services": {"enabled": ["charts", "reports"]}}, project / ".phlo"
    ).rendered()

    dependents, left_alone = change_plan.going_with(
        SERVICES,
        rendered,
        ["charts"],
        chosen={"postgres", "engine", "charts", "reports"},
        running={"postgres", "engine", "charts", "charts-proxy", "reports"},
    )

    assert dependents == ["reports"]
    assert left_alone == ["charts-proxy", "charts-setup"]


@pytest.mark.parametrize(
    ("chosen", "left_alone"),
    [
        (["dashboards"], ["charts-proxy", "collector"]),
        (["dashboards", "collector"], []),
    ],
)
def test_a_tool_that_came_along_leaves_unless_someone_chose_it(
    chosen: list[str], left_alone: list[str]
) -> None:
    services = {
        **SERVICES,
        "collector": _service("collector", tool=_CARD, depends_on=["charts-proxy"]),
        "dashboards": _service("dashboards", tool=_CARD, depends_on=["collector"]),
    }
    rendered = {
        "dashboards": {"depends_on": {"collector": {}}},
        "collector": {"depends_on": {"charts-proxy": {}}},
        "charts-proxy": {},
        "postgres": {},
    }

    found = change_plan.going_with(
        services, rendered, ["dashboards"], chosen=["postgres", *chosen], running=rendered
    )

    assert found == ([], left_alone)


def test_what_is_removed_leaves_the_settings_and_the_rest_runs_on(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "phlo.yaml").write_text("# Ours\nservices:\n  enabled: [charts]\n")
    gone: list[list[str]] = []
    monkeypatch.setattr(
        remove_module, "running_services", lambda *_args: ["postgres", "engine", "charts"]
    )
    monkeypatch.setattr(
        remove_module, "remove_containers", lambda *given: gone.append(list(given[2])) or True
    )
    assert _names(_check(remove_module.remove_cmd, "charts")["stops"]) == ["charts"]
    assert gone == []

    done = CliRunner().invoke(remove_module.remove_cmd, ["charts", "--yes", "--json"])

    assert done.exit_code == 0, done.output
    result = json.loads(done.stdout)["data"]
    assert (result["removed"], result["stopped"]) == (["charts"], True)
    assert gone and gone[0][0] == "charts"
    text = (project / "phlo.yaml").read_text()
    assert text.startswith("# Ours\n")
    assert yaml.safe_load(text)["services"]["disabled"] == ["charts"]


def test_only_the_services_a_change_touches_are_made_again(
    tmp_path: Path, compose_calls: list[list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    running.restart_services(tmp_path, "shop", [])
    assert compose_calls == []
    running.restart_services(tmp_path, "shop", ["dagster"])
    assert compose_calls[0][-4:] == ["up", "-d", "--no-deps", "dagster"]
    assert "phlo services start" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("state", "exit_code", "health", "restarts", "broken"),
    [
        ("running", None, "starting", "0", False),
        ("running", None, "healthy", "1", False),
        ("exited", 0, None, "0", False),
        ("exited", 1, None, "0", True),
        ("dead", None, None, "0", True),
        ("running", None, "unhealthy", "0", True),
        # Up for a few seconds each time.
        ("running", None, "starting", "7", True),
    ],
)
def test_a_slow_service_is_not_a_broken_one(
    monkeypatch: pytest.MonkeyPatch,
    state: str,
    exit_code: int | None,
    health: str | None,
    restarts: str,
    broken: bool,
) -> None:
    status = SimpleNamespace(service="charts", state=state, exit_code=exit_code, health=health)
    container = SimpleNamespace(service="charts", name="shop-charts-1")
    backend = SimpleNamespace(
        name="docker",
        project_service_statuses=lambda _project, *, deadline: [status],
        list_project_containers=lambda _project: [container],
    )
    monkeypatch.setattr(running, "select_project_container_backend", lambda: backend)
    monkeypatch.setattr(
        running, "run_compose", lambda cmd, **_kwargs: CompletedProcess(cmd, 0, restarts, "")
    )
    assert running.broken_among("shop", ["charts"]) == (["charts"] if broken else [])
    assert running.broken_among("shop", ["engine"]) == []


def test_volumes_stay_when_nobody_can_say_which_are_new(compose_calls: list[list[str]]) -> None:
    running.remove_new_volumes("shop", None)
    running.remove_new_volumes("shop", {"shop_data"})
    assert all("rm" not in call for call in compose_calls)


def test_files_and_packages_are_put_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    present, taken_out = {"phlo": "1"}, []
    monkeypatch.setattr(project_before, "installed_packages", lambda: dict(present))
    monkeypatch.setattr(project_before, "uninstall", taken_out.extend)
    settings, lock = tmp_path / "phlo.yaml", tmp_path / "uv.lock"
    settings.write_text("before")
    settings.chmod(0o640)
    before = project_before.ProjectBefore.of(tmp_path)

    settings.unlink()
    lock.write_text("new")
    roles = tmp_path / "access" / "roles.yaml"
    roles.parent.mkdir(parents=True)
    roles.write_text("new")
    present["phlo-charts"] = "1"
    before.put_back()

    assert settings.read_text() == "before" and settings.stat().st_mode & 0o777 == 0o640
    assert not lock.exists() and not roles.exists() and taken_out == ["phlo-charts"]


def test_services_come_and_go_in_the_file_that_lists_them(project: Path) -> None:
    (project / "phlo.yaml").write_text("name: shop\ninclude: [services.yaml]\n")
    listed = project / "services.yaml"
    listed.write_text("# What runs\nservices:\n  enabled: []\n")

    result = CliRunner().invoke(add_module.add_cmd, ["charts", "--no-start"])

    assert result.exit_code == 0, result.output
    assert "Updated: services.yaml" in result.output
    assert listed.read_text().startswith("# What runs\n")
    assert yaml.safe_load(listed.read_text())["services"]["enabled"] == ["charts"]
    result = CliRunner().invoke(remove_module.remove_cmd, ["charts", "--yes", "--keep-running"])
    assert result.exit_code == 0, result.output
    assert "charts" not in yaml.safe_load(listed.read_text())["services"]["enabled"]
    assert (project / "phlo.yaml").read_text() == "name: shop\ninclude: [services.yaml]\n"


def _edited_after_planning(
    module: ModuleType, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = module.plan_change

    def planned(*args: Any, **options: Any) -> Any:
        result = plan(*args, **options)
        (project / "phlo.yaml").write_text("name: edited\n")
        return result

    monkeypatch.setattr(module, "plan_change", planned)


def test_an_edit_in_the_meantime_stops_the_change_before_it_does_anything(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "phlo.yaml").write_text("services:\n  enabled: [charts]\n")
    gone: list[object] = []
    monkeypatch.setattr(remove_module, "running_services", lambda *_args: ["charts"])
    monkeypatch.setattr(remove_module, "remove_containers", lambda *given: gone.append(given))
    _edited_after_planning(remove_module, project, monkeypatch)

    result = CliRunner().invoke(remove_module.remove_cmd, ["charts", "--yes"])

    assert result.exit_code == 1
    assert "phlo.yaml was edited in the meantime" in result.output
    assert gone == [] and (project / "phlo.yaml").read_text() == "name: edited\n"


def test_an_edit_in_the_meantime_stays_when_adding_is_undone(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "phlo.yaml").write_text("name: shop\n")
    _edited_after_planning(add_module, project, monkeypatch)

    result = CliRunner().invoke(add_module.add_cmd, ["charts", "--no-start"])

    assert result.exit_code == 1
    assert "phlo.yaml was edited in the meantime" in result.output
    assert (project / "phlo.yaml").read_text() == "name: edited\n"


@pytest.mark.parametrize(
    "off",
    [
        "services: {disabled: [postgres, reports]}",
        "services: {disabled: [reports], postgres: {enabled: false}}",
    ],
)
def test_adding_a_service_turns_what_it_needs_on_again(off: str) -> None:
    changed = change_plan.with_added(yaml.safe_load(off), ["charts"], SERVICES)
    assert {"charts", "postgres"} <= change_plan.chosen(SERVICES, changed)
    assert "reports" not in change_plan.chosen(SERVICES, changed)
