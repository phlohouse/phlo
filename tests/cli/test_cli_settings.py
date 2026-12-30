"""Settings are listed in plain words, changed with what reads them, and put back on failure."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from click import ClickException
from click.testing import CliRunner, Result

from phlo.cli.commands import settings as settings_module
from phlo.cli.commands.services import setting_change
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.config.project_secrets import read_project_secrets, update_project_secrets
from phlo.hostjobs import store
from phlo.hostjobs.helper import JOB_ENV
from phlo.plugins.discovery import ServiceDefinition
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.plugins.discovery.setting_card import SettingCard
from tests.support import FakeDiscovery

if TYPE_CHECKING:
    from pathlib import Path

_LIMIT = {
    "key": "env.ENGINE_RUNS",
    "title": "How many runs go at once",
    "group": "runs",
    "default": 4,
    "at_least": 1,
    "choices": [{"value": 4, "label": "4"}, {"value": 8, "label": "8"}],
}


def _service(name: str, **parts: Any) -> ServiceDefinition:
    settings = SettingCard.parse_all(name, parts.pop("settings", None))
    return ServiceDefinition(
        name=name, description=name, image=f"{name}:1", settings=settings, default=True, **parts
    )


SERVICES = {
    service.name: service
    for service in (
        _service(
            "engine",
            settings=[_LIMIT],
            compose={"environment": {"RUNS": "${ENGINE_RUNS:-4}"}},
            env_vars={"ENGINE_RUNS": {"default": 4}},
        ),
        _service("phlo-api"),
        _service("vault", tls={"certificate": True}),
    )
}


class Discovery(FakeDiscovery):
    def __init__(self) -> None:
        super().__init__(SERVICES, default_names=tuple(SERVICES))


class Containers:
    """Stands for the running services, and writes down what is asked of them."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, list[str]]] = []
        self.sick: set[str] = set()

    def running_services(self) -> list[str]:
        return list(SERVICES)

    def recreate(self, names: list[str]) -> None:
        self.asked.append(("recreate", list(names)))

    def start(self, names: list[str]) -> None:
        self.asked.append(("start", list(names)))

    def remove_orphans(self, name: str) -> None:
        self.asked.append(("remove", [name]))

    def wait_healthy(self, names: list[str], _seconds: float) -> list[str]:
        # The old settings work, so only the first start is a sick one.
        return [name for name in names if name in self.sick and len(self.asked) == 1]

    def last_words(self, _name: str) -> list[str]:
        return ["cannot read ENGINE_RUNS"]


@pytest.fixture
def containers(monkeypatch: pytest.MonkeyPatch) -> Containers:
    stands_in = Containers()
    monkeypatch.setattr(setting_change, "_containers", lambda _root: stands_in)
    return stands_in


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, containers: Containers) -> Path:
    from phlo.cli.commands.services.utils import plan_stack, write_stack

    monkeypatch.setattr(settings_module, "ServiceDiscovery", Discovery)
    monkeypatch.setattr(setting_change, "ServiceDiscovery", Discovery)
    monkeypatch.setattr(settings_module, "_catalog_has_branches", lambda: True)
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".gitignore").write_text(SHARED_LAYOUT_MARKER)
    (tmp_path / "phlo.yaml").write_text("# Ours\nname: shop\n")
    monkeypatch.chdir(tmp_path)
    write_stack(plan_stack(Discovery(), {"name": "shop"}, phlo_dir), {"name": "shop"}, phlo_dir)
    return tmp_path


def _run(*words: str) -> Result:
    return CliRunner().invoke(settings_module.settings_group, list(words))


def _answer(*words: str) -> dict[str, Any]:
    result = _run(*words, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def _files(root: Path) -> dict[str, bytes]:
    """Every file but the log of commands, which a refused command is in too."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and path.parent.name != "audit"
    }


def _saved(root: Path) -> dict[str, Any]:
    return yaml.safe_load((root / "phlo.yaml").read_text())


def _listed() -> dict[str, dict[str, Any]]:
    return {item["name"]: item for item in _answer("list")["settings"]}


def test_the_list_holds_the_settings_of_phlo_and_of_the_services_that_run(project: Path) -> None:
    listed = _listed()
    assert listed["env.ENGINE_RUNS"]["value"] == 4
    assert listed["wap.enabled"]["value"] is False and listed["wap.enabled"]["ready"]
    # Checked first, so there is something to approve.
    assert listed["wap.require_approval"]["ready"] is False
    # Something here can be encrypted; nothing here asks for a password.
    assert "tls.enabled" in listed and "query_auth.enabled" not in listed

    said = _run("list").output
    assert "Running pipelines" in said and "How many runs go at once: 4" in said


def test_new_data_cannot_wait_for_its_checks_without_branches(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings_module, "_catalog_has_branches", lambda: False)
    assert "wap.enabled" not in _listed() and _answer("list")["branches"] is False
    (project / "phlo.yaml").write_text("name: shop\nwap: {enabled: true}\n")
    assert _listed()["wap.enabled"]["value"] is True


@pytest.mark.parametrize("looks_after", [True, False])
def test_it_says_whether_anything_acts_on_the_settings_for_tables(
    project: Path, monkeypatch: pytest.MonkeyPatch, looks_after: bool
) -> None:
    orchestrator = SimpleNamespace(looks_after_tables=lambda: looks_after)
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator", lambda: orchestrator
    )
    assert _answer("list")["looks_after_tables"] is looks_after


def test_a_value_written_by_hand_is_shown_as_one(project: Path) -> None:
    (project / "phlo.yaml").write_text("name: shop\nenv: {ENGINE_RUNS: 7}\n")
    item = _listed()["env.ENGINE_RUNS"]
    assert item["value"] == 7
    assert item["choices"][-1] == {"value": 7, "label": "7, set by hand"}


def test_a_time_zone_is_typed_and_checked(project: Path) -> None:
    item = _listed()["timezone"]
    assert (item["value"], item["choices"]) == ("UTC", [])
    assert "Time zone of days and schedules: UTC" in _run("list").output
    change = _answer("set", "timezone=Europe/London", "--check")
    # The engine of this project is no orchestrator.
    assert change["restarts"] == ["phlo-api"]
    assert "timezone: Europe/London" in change["files"][0]["after"]
    refused = _run("set", "timezone=Europe/Lodnon")
    assert refused.exit_code != 0
    assert "did you mean Europe/London" in refused.output


def test_a_check_says_what_restarts_and_changes_nothing(
    project: Path, containers: Containers
) -> None:
    before = _files(project)
    change = _answer("set", "env.ENGINE_RUNS=8", "--check")
    assert (change["restarts"], change["starts"], change["stops"]) == (["engine"], [], [])
    assert change["files"][0]["after"].startswith("# Ours\n")
    # Read from phlo.yaml when it starts, and nothing phlo generates says so.
    assert _answer("set", "api.audit=true", "--check")["restarts"] == ["phlo-api"]
    assert _answer("set", "changes.commit=true", "--check")["restarts"] == []
    assert _files(project) == before and containers.asked == []


def test_a_change_restarts_only_what_reads_it_and_going_back_leaves_no_trace(
    project: Path, containers: Containers
) -> None:
    _answer("set", "env.ENGINE_RUNS=8", "changes.review=required")
    assert _saved(project) == {
        "name": "shop",
        "env": {"ENGINE_RUNS": 8},
        "changes": {"review": "required"},
    }
    assert containers.asked == [("recreate", ["engine"])]

    _answer("set", "env.ENGINE_RUNS=", "changes.review=optional")
    assert _saved(project) == {"name": "shop"}


def test_what_is_so_already_restarts_nothing(project: Path, containers: Containers) -> None:
    before = _files(project)
    assert "Nothing changed" in _run("set", "env.ENGINE_RUNS=4").output
    assert _files(project) == before and containers.asked == []


def test_a_service_that_does_not_come_back_gets_its_old_settings(
    project: Path, containers: Containers
) -> None:
    before = _files(project)
    containers.sick = {"engine"}
    result = _run("set", "env.ENGINE_RUNS=8")
    assert result.exit_code == 1
    assert "cannot read ENGINE_RUNS" in result.output
    assert "The settings are as they were before." in result.output
    assert _files(project) == before
    assert containers.asked == [("recreate", ["engine"]), ("recreate", ["engine"])]


def test_secrets_go_with_the_settings_and_come_back_with_them(
    project: Path, containers: Containers
) -> None:
    update_project_secrets(project / ".phlo", {"KEY": "old", "GONE": "kept"})

    def change() -> setting_change.SettingChange:
        planned = setting_change.plan(project, {"name": "shop", "env": {"ENGINE_RUNS": 8}}, ())
        planned.secrets = {"KEY": "new", "GONE": None, "MORE": "added"}
        return planned

    def refuse() -> None:
        assert read_project_secrets(project / ".phlo")["KEY"] == "new"
        raise ClickException("another file says something else")

    before = _files(project)
    with pytest.raises(ClickException, match="The settings are as they were before"):
        setting_change.apply(project, change(), report=print, check=refuse)
    assert read_project_secrets(project / ".phlo") == {"KEY": "old", "GONE": "kept"}
    assert {**_files(project), ".phlo/secrets/.env": b""} == {**before, ".phlo/secrets/.env": b""}

    setting_change.apply(project, change(), report=print, broken=[])
    assert read_project_secrets(project / ".phlo") == {"KEY": "new", "MORE": "added"}
    assert _saved(project)["env"] == {"ENGINE_RUNS": 8}


def test_a_service_that_runs_as_a_process_restarts_as_one(
    project: Path, containers: Containers, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``phlo services start --native`` in a project that could use containers."""
    monkeypatch.setattr(containers, "running_services", lambda: ["vault"])
    monkeypatch.setattr(setting_change.processes, "running", lambda _root: ["engine", "phlo-api"])
    asked: list[list[str]] = []

    def restart(names: list[str]) -> None:
        asked.append(names)
        if len(asked) == 2:
            raise ClickException("engine did not start again.")

    monkeypatch.setattr(setting_change.processes, "restart", restart)
    assert _answer("set", "env.ENGINE_RUNS=8")["restarts"] == ["engine"]
    assert (asked, containers.asked) == ([["engine"]], [])

    before = _files(project)
    result = _run("set", "env.ENGINE_RUNS=4")
    assert result.exit_code == 1 and "engine did not start again" in result.output
    assert _files(project) == before and asked == [["engine"]] * 3


@pytest.mark.parametrize(
    ("asked", "said"),
    [
        (("wap.require_approval=true",), "wap.require_approval needs wap.enabled, which is off"),
        (("alerts.events.run_failed=false",), "needs alerts, which is off"),
        (("nothing.like_it=true",), "no setting called nothing.like_it"),
        (("wap.enabled",), "is not NAME=VALUE"),
        (("env.ENGINE_RUNS=many",), "env.ENGINE_RUNS cannot be 'many'"),
        (("env.ENGINE_RUNS=0",), "env.ENGINE_RUNS is 1 or more"),
        (("changes.review=sometimes",), "changes.review"),
        (("wap.enabled=[",), "cannot be read as a value"),
        (("wap.enabled=n",), "wap.enabled is true or false"),
    ],
)
def test_what_cannot_be_is_refused_before_anything_changes(
    project: Path, asked: tuple[str, ...], said: str
) -> None:
    before = _files(project)
    result = _run("set", *asked)
    assert result.exit_code == 1 and said in result.output
    assert _files(project) == before


def test_what_another_setting_needs_cannot_go_off_under_it(project: Path) -> None:
    _answer("set", "wap.enabled=true", "wap.require_approval=true")
    assert "cannot go off while wap.require_approval is on" in _run("set", "wap.enabled=").output


def test_a_setting_goes_off_together_with_what_needs_it(project: Path) -> None:
    _answer("set", "wap.enabled=true", "wap.require_approval=true")
    _answer("set", "wap.enabled=", "wap.require_approval=")
    assert _saved(project) == {"name": "shop"}


def test_a_new_service_that_does_not_start_is_removed_again(
    project: Path, containers: Containers, monkeypatch: pytest.MonkeyPatch
) -> None:
    was, plan_stack = Discovery(), setting_change.plan_stack
    without = FakeDiscovery(
        {name: service for name, service in SERVICES.items() if name != "vault"},
        default_names=("engine", "phlo-api"),
    )

    def planned(_discovery: Any, config: dict[str, Any], phlo_dir: Path) -> Any:
        return plan_stack(was if config.get("changes") else without, config, phlo_dir)

    monkeypatch.setattr(setting_change, "plan_stack", planned)
    monkeypatch.setattr(containers, "running_services", lambda: ["engine", "phlo-api", "vault"])
    containers.sick = {"vault"}
    before = _files(project)
    result = _run("set", "changes.review=required")
    assert (result.exit_code, "vault did not start" in result.output) == (1, True)
    assert _files(project) == before
    assert containers.asked == [("start", ["vault"]), ("remove", ["engine"])]


def test_a_page_can_turn_terminals_off_and_not_on(
    project: Path, containers: Containers, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(JOB_ENV, "job")
    for words in (["terminal.enabled=true"], ["wap.enabled=true", "terminal.enabled=true"]):
        refused = _run("set", *words)
        assert refused.exit_code == 1
        assert "only be turned on at the lakehouse's computer" in refused.output
        assert "phlo settings set terminal.enabled=true" in refused.output
    assert _saved(project) == {"name": "shop"}
    assert _listed()["terminal.enabled"]["command"] == "phlo settings set terminal.enabled=true"
    monkeypatch.delenv(JOB_ENV)
    monkeypatch.setattr(settings_module.os, "name", "posix")
    turned_on = _run("set", "terminal.enabled=true")
    assert turned_on.exit_code == 0 and "open a shell on this computer" in turned_on.output
    assert containers.asked == []
    monkeypatch.setenv(JOB_ENV, "job")
    assert _run("set", "terminal.enabled=false").exit_code == 0
    assert _saved(project) == {"name": "shop"}


@pytest.mark.parametrize(("kind", "turns_on"), [("terminal.on", True), ("settings.set", False)])
def test_the_button_that_works_only_at_this_computer_turns_terminals_on(
    project: Path,
    containers: Containers,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    turns_on: bool,
) -> None:
    monkeypatch.setattr(settings_module.os, "name", "posix")
    details = {} if kind == "terminal.on" else {"changes": ["terminal.enabled=true"]}
    job = store.ask(project, kind, details, "dana")
    store.keep(project, job)
    monkeypatch.setenv(JOB_ENV, job.id)
    assert (_run("set", "terminal.enabled=true").exit_code == 0) is turns_on
    assert ("terminal" in _saved(project)) is turns_on


def test_alerts_keep_their_address_when_one_kind_goes_off(project: Path) -> None:
    (project / "phlo.yaml").write_text("name: shop\nalerts: https://example.test/hook\n")
    _answer("set", "alerts.events.backup_failed=false")
    alerts = _saved(project)["alerts"]
    assert alerts["to"] == "https://example.test/hook"
    assert "backup_failed" not in alerts["events"] and "run_failed" in alerts["events"]
    _answer("set", "alerts.events.backup_failed=true")
    assert "events" not in _saved(project)["alerts"]


@pytest.mark.parametrize(
    "block",
    [
        "not a list",
        [{"key": "trino"}],
        [{**_LIMIT, "colour": "red"}],
        [{**_LIMIT, "group": "other"}],
        [{**_LIMIT, "default": 5}],
        [{**_LIMIT, "choices": None}],
        [{**_LIMIT, "key": "Runs"}],
        [{**_LIMIT, "at_least": "one"}],
    ],
)
def test_a_package_that_describes_a_setting_wrongly_is_told(block: Any) -> None:
    with pytest.raises(ValueError, match="engine"):
        SettingCard.parse_all("engine", block)


def test_the_settings_of_every_package_have_an_answer_phlo_accepts() -> None:
    """Each choice of each service makes a phlo.yaml that phlo reads."""
    from phlo.config_schema import ProjectConfig
    from phlo.project_settings import settings_of, value_of, with_values

    services = ServiceDiscovery().discover().values()
    cards = {card.name: card for card in settings_of(services, containers=True)}
    assert {"trino.audit_log", "env.PHLO_DAGSTER_MAX_RUNS", "query_auth.enabled"} <= cards.keys()
    base = {"name": "shop", "alerts": "https://example.test", "tls": {"enabled": True}}
    base["wap"] = {"enabled": True}
    for name, card in cards.items():
        for choice in card.choices:
            if any(other.needs == card.key for other in cards.values()):
                continue
            changed = with_values(base, cards, {name: choice.value})
            ProjectConfig.model_validate(changed)
            assert value_of(changed, card) == (
                card.default if choice.value is None else choice.value
            )


def test_a_setting_is_changed_in_the_file_that_has_it(
    project: Path, containers: Containers
) -> None:
    (project / "phlo.yaml").write_text("# Ours\nname: shop\ninclude: [config/*.yaml]\n")
    (project / "config").mkdir()
    env = project / "config" / "env.yaml"
    env.write_text("# How hard it works\nenv:\n  ENGINE_RUNS: 2 # few\n")
    main = (project / "phlo.yaml").read_text()

    change = _answer("set", "env.ENGINE_RUNS=8")

    assert [file["path"] for file in change["files"]] == ["config/env.yaml"]
    assert containers.asked == [("recreate", ["engine"])]
    assert (project / "phlo.yaml").read_text() == main
    assert env.read_text().startswith("# How hard it works\nenv:\n  ENGINE_RUNS: 8")


def test_a_split_setting_that_does_not_work_is_put_back(
    project: Path, containers: Containers
) -> None:
    (project / "phlo.yaml").write_text("name: shop\ninclude: [env.yaml]\n")
    (project / "env.yaml").write_text("env:\n  ENGINE_RUNS: 2\n")
    before = {name: (project / name).read_text() for name in ("phlo.yaml", "env.yaml")}
    containers.sick = {"engine"}

    assert _run("set", "env.ENGINE_RUNS=many").exit_code != 0

    assert {name: (project / name).read_text() for name in before} == before


def test_a_setting_in_two_files_is_refused_with_both_named(project: Path) -> None:
    (project / "phlo.yaml").write_text("name: shop\ninclude: [more.yaml]\n")
    (project / "more.yaml").write_text("name: other\n")
    refused = _run("list")
    assert refused.exit_code != 0
    assert "name is set in both phlo.yaml and more.yaml" in refused.output


def test_an_edit_in_the_meantime_is_reported_and_stays(
    project: Path, containers: Containers, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply = setting_change.apply

    def edited_first(root: Path, *args: Any, **options: Any) -> None:
        (root / "phlo.yaml").write_text("name: edited\n")
        apply(root, *args, **options)

    monkeypatch.setattr(setting_change, "apply", edited_first)
    result = _run("set", "env.ENGINE_RUNS=8")
    assert result.exit_code == 1
    assert "phlo.yaml was edited in the meantime" in result.output
    assert _saved(project) == {"name": "edited"}
    assert containers.asked == []
