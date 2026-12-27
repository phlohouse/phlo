"""Tests for "phlo services add" install selection after removal and re-enable.

Removing then re-adding a service must clear its disabled state so the
service is selected for install again on the next compose regeneration.
"""

from __future__ import annotations

import subprocess

import click
import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands.services import first_start
from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.plugins.discovery import ServiceDefinition
from tests.support import FakeDiscovery, _service

pytestmark = pytest.mark.usefixtures("installed_once")


def test_services_add_clears_disabled_after_remove_and_reenables_install_selection(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """Verify remove+add clears disabled state and re-selects the service for install."""
    postgres = _service("postgres", default=True)
    prometheus = _service("prometheus")
    services = {postgres.name: postgres, prometheus.name: prometheus}

    class AddRemoveFakeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return services

        def get_default_services(self, disabled_services=None) -> list[ServiceDefinition]:
            return [postgres]

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / ".gitignore").write_text(SHARED_LAYOUT_MARKER)
    config_file = tmp_path / "phlo.yaml"
    config_file.write_text(
        yaml.dump(
            {
                "services": {
                    "enabled": ["prometheus"],
                    "disabled": [],
                }
            },
            sort_keys=False,
        )
    )

    from phlo.cli.commands.services import add as add_module
    from phlo.cli.commands.services import remove as remove_module

    monkeypatch.setattr(add_module, "ServiceDiscovery", AddRemoveFakeDiscovery)
    monkeypatch.setattr(remove_module, "ServiceDiscovery", AddRemoveFakeDiscovery)

    runner = CliRunner()
    remove_result = runner.invoke(
        remove_module.remove_cmd, ["prometheus", "--keep-running", "--yes"]
    )
    assert remove_result.exit_code == 0

    after_remove = yaml.safe_load(config_file.read_text())
    assert after_remove["services"]["enabled"] == []
    assert after_remove["services"]["disabled"] == ["prometheus"]

    add_result = runner.invoke(add_module.add_cmd, ["prometheus", "--no-start"])
    assert add_result.exit_code == 0

    after_add = yaml.safe_load(config_file.read_text())
    assert after_add["services"]["enabled"] == ["prometheus"]
    assert after_add["services"]["disabled"] == []
    compose = yaml.safe_load((tmp_path / ".phlo" / "docker-compose.yml").read_text())
    assert "prometheus" in compose["services"]


def test_services_add_normalizes_enabled_disabled_lists(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """Verify add command normalizes configured enabled/disabled service lists."""
    postgres = _service("postgres", default=True)
    minio = _service("minio", default=True)
    prometheus = _service("prometheus")
    services = {svc.name: svc for svc in [postgres, minio, prometheus]}

    class NormalizeFakeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return services

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    config_file = tmp_path / "phlo.yaml"
    config_file.write_text(
        yaml.dump(
            {
                "services": {
                    "enabled": [" prometheus ", "PROMETHEUS", "minio", "", 42],
                    "disabled": [" prometheus ", " POSTGRES ", None],
                }
            },
            sort_keys=False,
        )
    )

    from phlo.cli.commands.services import add as add_module

    monkeypatch.setattr(add_module, "ServiceDiscovery", NormalizeFakeDiscovery)

    runner = CliRunner()
    add_result = runner.invoke(add_module.add_cmd, ["prometheus", "--no-start"])
    assert add_result.exit_code == 0

    after_add = yaml.safe_load(config_file.read_text())
    assert after_add["services"]["enabled"] == ["minio", "prometheus"]
    assert after_add["services"]["disabled"] == ["postgres"]


def test_services_add_remove_report_malformed_phlo_yaml_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("name: [unterminated\n")

    from phlo.cli.commands.services import add as add_module
    from phlo.cli.commands.services import remove as remove_module

    runner = CliRunner()
    for command, args in (
        (add_module.add_cmd, ["prometheus", "--no-start"]),
        (remove_module.remove_cmd, ["prometheus", "--keep-running"]),
    ):
        result = runner.invoke(command, args)

        assert result.exit_code == 1
        assert "invalid phlo.yaml" in result.output
        assert "Traceback" not in result.output
        assert not isinstance(result.exception, yaml.YAMLError)


def test_services_add_installs_the_package_of_a_registry_service(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """A service the registry lists is installed, then added, in one command."""
    from phlo.cli.commands.services import add as add_module
    from phlo.plugins.registry_client import RegistryPlugin

    grafana = _service("grafana")
    services: dict[str, ServiceDefinition] = {}
    installed: list[list[str]] = []

    class InstallingFakeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return dict(services)

    def fake_install(packages: list[str]) -> str:
        installed.append(packages)
        services["grafana"] = grafana
        return "project"

    entry = RegistryPlugin(
        name="grafana",
        type="service",
        package="phlo-grafana",
        version=None,
        description="Dashboards",
        author="Phlo Team",
        homepage=None,
        tags=[],
        verified=True,
        core=False,
    )
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("services:\n  enabled: []\n")
    monkeypatch.setattr(add_module, "ServiceDiscovery", InstallingFakeDiscovery)
    monkeypatch.setattr("phlo.plugins.registry_client.get_plugin", lambda name: entry)
    monkeypatch.setattr("phlo.plugins.project_install.install_packages", fake_install)

    result = CliRunner().invoke(add_module.add_cmd, ["grafana", "--no-start"])

    assert result.exit_code == 0, result.output
    assert installed == [["phlo-grafana"]]
    assert yaml.safe_load((tmp_path / "phlo.yaml").read_text())["services"]["enabled"] == [
        "grafana"
    ]


def test_services_add_reports_a_package_it_cannot_install(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    from phlo.cli.commands.services import add as add_module
    from phlo.plugins.project_install import PluginInstallError
    from phlo.plugins.registry_client import RegistryPlugin

    class EmptyDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {}

    def refuse(packages: list[str]) -> str:
        raise PluginInstallError("phlo-grafana is not published with phlo 0.19.0")

    entry = RegistryPlugin(
        name="grafana",
        type="service",
        package="phlo-grafana",
        version=None,
        description="Dashboards",
        author="Phlo Team",
        homepage=None,
        tags=[],
        verified=True,
        core=False,
    )
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("services:\n  enabled: []\n")
    monkeypatch.setattr(add_module, "ServiceDiscovery", EmptyDiscovery)
    monkeypatch.setattr("phlo.plugins.registry_client.get_plugin", lambda name: entry)
    monkeypatch.setattr("phlo.plugins.project_install.install_packages", refuse)

    result = CliRunner().invoke(add_module.add_cmd, ["grafana", "--no-start"])

    assert result.exit_code == 1
    assert "phlo-grafana is not published with phlo 0.19.0" in result.output
    assert "Traceback" not in result.output


def test_adding_another_service_does_not_point_dagster_at_an_observer(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Without an observer running, every command would wait for one and warn."""
    from phlo.cli.commands.services import add as add_module
    from phlo.cli.main import cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OBSERVE_HTTP_ENDPOINT", raising=False)
    (tmp_path / "phlo.yaml").write_text("name: lake\n")
    init = CliRunner().invoke(cli, ["services", "init", "--no-dev", "--force"])
    assert init.exit_code == 0, init.output

    result = CliRunner().invoke(add_module.add_cmd, ["postgrest", "--no-start"])

    assert result.exit_code == 0, result.output
    assert (
        "OBSERVE_HTTP_ENDPOINT: http" not in (tmp_path / ".phlo" / "docker-compose.yml").read_text()
    )


def test_adding_the_observer_points_dagster_at_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """Dagster containers send events to the in-stack observer, not the host's localhost."""
    from phlo.cli.commands.services import add as add_module
    from phlo.cli.main import cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OBSERVE_HTTP_ENDPOINT", raising=False)
    (tmp_path / "phlo.yaml").write_text("name: lake\n")
    init = CliRunner().invoke(cli, ["services", "init", "--no-dev", "--force"])
    assert init.exit_code == 0, init.output

    result = CliRunner().invoke(add_module.add_cmd, ["phlo-observer", "--no-start"])

    assert result.exit_code == 0, result.output
    compose = yaml.safe_load((tmp_path / ".phlo" / "docker-compose.yml").read_text())
    for name in ("dagster", "dagster-daemon"):
        environment = compose["services"][name]["environment"]
        assert environment["OBSERVE_HTTP_ENDPOINT"] == "http://phlo-observer:8080/v1/events"


def test_services_add_restarts_dagster_after_installing_a_package(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """Dagster installs project packages on start, so it is restarted to load the new one."""
    from phlo.cli.commands.services import add as add_module
    from phlo.cli.commands.services import running as running_module
    from phlo.plugins.registry_client import RegistryPlugin

    kafka = _service("kafka")
    loads_packages = {
        name: ServiceDefinition(
            name=name,
            description=name,
            default=True,
            image="x",
            host_identity={"home": "/opt/dagster"},
        )
        for name in ("dagster", "dagster-code")
    }
    services: dict[str, ServiceDefinition] = {}
    commands: list[list[str]] = []

    class InstallingFakeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {**loads_packages, **services}

        def get_default_services(self, disabled_services=None) -> list[ServiceDefinition]:
            return list(loads_packages.values())

    def fake_install(packages: list[str]) -> str:
        services["kafka"] = kafka
        return "project"

    def fake_compose(cmd, **_kwargs):
        commands.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    entry = RegistryPlugin(
        name="kafka",
        type="service",
        package="phlo-kafka",
        version=None,
        description="Kafka",
        author="Phlo Team",
        homepage=None,
        tags=[],
        verified=True,
        core=False,
    )
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("services:\n  enabled: []\n")
    monkeypatch.setattr(add_module, "ServiceDiscovery", InstallingFakeDiscovery)
    for module in (running_module, first_start):
        monkeypatch.setattr(module, "compose_base_cmd", lambda **_kwargs: ["compose"])
        monkeypatch.setattr(module, "run_compose", fake_compose)
    monkeypatch.setattr(add_module, "get_project_name", lambda: "lake")
    monkeypatch.setattr("phlo.plugins.registry_client.get_plugin", lambda name: entry)
    monkeypatch.setattr("phlo.plugins.project_install.install_packages", fake_install)
    # Kafka never really starts here, and the wait for it lasts a minute.
    monkeypatch.setattr(first_start, "_wait_until_ready", lambda *_args: [])
    # Kafka's own hook is another process, which would wait a minute for it as well.
    hooks: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        first_start,
        "_run_service_hooks",
        lambda step, names, **_kwargs: hooks.append((step, names)),
    )

    result = CliRunner().invoke(add_module.add_cmd, ["kafka"])

    assert result.exit_code == 0, result.output
    # Only the new service: with a new password, Compose would make all the others again.
    assert [command for command in commands if command[0] == "compose"] == [
        ["compose", "up", "--quiet-pull", "-d", "--no-deps", "kafka"],
        ["compose", "restart", "dagster", "dagster-code"],
    ]
    assert hooks == [("post_start", ["kafka"])]


def test_services_add_holds_back_a_service_whose_required_settings_are_unset(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """oauth2-proxy without an IdP would crash-loop, so it is added but not started."""
    from phlo.cli.commands.services import add as add_module

    oauth = ServiceDefinition(
        name="oauth2-proxy",
        description="OAuth proxy",
        category="auth",
        env_vars={
            "OAUTH2_PROXY_OIDC_ISSUER_URL": {"description": "Issuer"},
            "OAUTH2_PROXY_CLIENT_SECRET": {"description": "Secret", "secret": True},
            "OAUTH2_PROXY_PROVIDER": {"default": "oidc", "description": "Provider"},
            "OAUTH2_PROXY_WHITELIST_DOMAINS": {"required": False, "description": "Derived"},
        },
    )
    pgweb = _service("pgweb")
    commands: list[list[str]] = []

    class AuthFakeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {oauth.name: oauth, pgweb.name: pgweb}

    def fake_compose(cmd, **_kwargs):
        commands.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo" / "overrides").mkdir(parents=True)
    (tmp_path / ".phlo" / "overrides" / ".env").write_text("OAUTH2_PROXY_OIDC_ISSUER_URL=\n")
    (tmp_path / ".phlo" / "secrets").mkdir()
    (tmp_path / ".phlo" / "secrets" / ".env").write_text("OAUTH2_PROXY_CLIENT_SECRET=\n")
    (tmp_path / "phlo.yaml").write_text("services:\n  enabled: []\n")
    monkeypatch.delenv("OAUTH2_PROXY_OIDC_ISSUER_URL", raising=False)
    monkeypatch.delenv("OAUTH2_PROXY_CLIENT_SECRET", raising=False)
    monkeypatch.setattr(add_module, "ServiceDiscovery", AuthFakeDiscovery)
    monkeypatch.setattr(first_start, "compose_base_cmd", lambda **_kwargs: ["compose"])
    monkeypatch.setattr(first_start, "run_compose", fake_compose)
    monkeypatch.setattr(add_module, "get_project_name", lambda: "lake")
    monkeypatch.setattr(first_start, "_wait_until_ready", lambda *_args: [])

    result = CliRunner().invoke(
        add_module.add_cmd, ["--service", "oauth2-proxy", "--service", "pgweb"]
    )

    assert result.exit_code == 0, result.output
    assert commands == [["compose", "up", "--quiet-pull", "-d", "--no-deps", "pgweb"]]
    assert "oauth2-proxy was added but not started until it is configured" in result.output
    assert (
        "OAUTH2_PROXY_OIDC_ISSUER_URL in .phlo/overrides/.env (or phlo.yaml env:)" in result.output
    )
    assert "OAUTH2_PROXY_CLIENT_SECRET in .phlo/secrets/.env" in result.output
    assert "WHITELIST_DOMAINS" not in result.output
    enabled = yaml.safe_load((tmp_path / "phlo.yaml").read_text())["services"]["enabled"]
    assert "oauth2-proxy" in enabled


def test_adding_the_catalog_points_containers_at_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """phlo-api and Dagster reach the catalogue in-network, not via the host's localhost."""
    from phlo.cli.commands.services import add as add_module
    from phlo.cli.main import cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_CATALOG_URL", raising=False)
    (tmp_path / "phlo.yaml").write_text("name: lake\n")
    init = CliRunner().invoke(cli, ["services", "init", "--no-dev", "--force"])
    assert init.exit_code == 0, init.output

    result = CliRunner().invoke(add_module.add_cmd, ["catalog", "--no-start"])

    assert result.exit_code == 0, result.output
    compose = yaml.safe_load((tmp_path / ".phlo" / "docker-compose.yml").read_text())
    for name in ("dagster", "dagster-daemon", "phlo-api"):
        environment = compose["services"][name]["environment"]
        assert environment["PHLO_CATALOG_URL"] == "http://catalog:8085", name


def test_adding_an_external_service_says_how_phlo_yaml_selects_it(capsys) -> None:
    """An outside-the-stack service renders nothing; the hint names its phlo.yaml block."""
    from phlo.cli.commands.services.add import _explain_external_services
    from phlo.plugins.discovery import ServiceDefinition

    bucket = ServiceDefinition(
        name="s3", description="bucket", external=True, provides={"object_store": {}}
    )
    container = ServiceDefinition(name="trino", description="engine", image="trino")
    _explain_external_services(["s3", "trino"], {"s3": bucket, "trino": container})
    out = capsys.readouterr().out
    assert "s3 runs outside the stack" in out
    assert "'object_store:' with 'provider: s3'" in out
    assert "trino" not in out


def test_services_remove_names_dependents_and_needs_yes_without_a_terminal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """Removing a service names what depends on it, and changes nothing until approved."""
    prometheus = _service("prometheus")
    grafana = _service("grafana", depends_on=["prometheus"])
    services = {prometheus.name: prometheus, grafana.name: grafana}

    class Discovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return services

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    config_file = tmp_path / "phlo.yaml"
    original = yaml.dump({"services": {"enabled": ["prometheus", "grafana"], "disabled": []}})
    config_file.write_text(original)

    from phlo.cli.commands.services import remove as remove_module

    regenerated: list[tuple] = []
    monkeypatch.setattr(remove_module, "ServiceDiscovery", Discovery)
    monkeypatch.setattr(remove_module, "write_stack", lambda *given: regenerated.append(given))

    refused = CliRunner().invoke(remove_module.remove_cmd, ["prometheus", "--keep-running"])

    assert refused.exit_code == 2, refused.output
    assert "This removes prometheus, grafana from phlo.yaml" in refused.stderr
    assert config_file.read_text() == original
    assert regenerated == []


def test_services_remove_json_reports_a_failed_stop(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """``stopped`` is what happened, not what was asked for."""
    import json

    prometheus = _service("prometheus")

    class Discovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {prometheus.name: prometheus}

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text(
        yaml.dump({"services": {"enabled": ["prometheus"], "disabled": []}})
    )

    from phlo.cli.commands.services import remove as remove_module

    monkeypatch.setattr(remove_module, "ServiceDiscovery", Discovery)
    monkeypatch.setattr(remove_module, "remove_containers", lambda *_args: False)
    monkeypatch.setattr(remove_module, "get_project_name", lambda: "lake")

    result = CliRunner().invoke(remove_module.remove_cmd, ["prometheus", "--yes", "--json"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["stopped"] is False
    assert "Could not stop prometheus" in result.stderr


def test_added_services_run_their_post_start_hooks_once_ready(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """PostgREST, Hasura and Superset are only usable after their post_start hook."""

    monkeypatch.chdir(tmp_path)
    (tmp_path / "docker-compose.yml").write_text(
        yaml.dump({"services": {"postgrest": {"image": "x"}, "postgres": {"image": "x"}}})
    )
    waited: list[list[str]] = []
    hooks: list[tuple[str, list[str]]] = []

    def none_slow(_project: str, names: list[str]) -> list[str]:
        assert hooks == []
        waited.append(names)
        return []

    monkeypatch.setattr(first_start, "_wait_until_ready", none_slow)
    monkeypatch.setattr(
        first_start,
        "_run_service_hooks",
        lambda name, services, **_kwargs: hooks.append((name, services)),
    )

    first_start.finish_setup(
        phlo_dir=tmp_path, project_name="shop", started=["postgrest", "phlo-s3"]
    )

    assert waited == [["postgrest"]]
    assert hooks == [("post_start", ["postgrest"])]


def test_what_a_new_service_talks_to_has_its_new_settings_before_the_setup(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Superset asks the API for tables in its setup, with a token that the API must know."""
    (tmp_path / "docker-compose.yml").write_text(yaml.dump({"services": {"superset": {}}}))
    done: list[tuple[str, list[str]]] = []

    class Ready:
        def wait_healthy(self, names: list[str], _timeout: float) -> list[str]:
            done.append(("wait", names))
            return []

    monkeypatch.setattr(first_start, "_stack", Ready)
    monkeypatch.setattr(
        first_start, "restart_services", lambda _dir, _name, names: done.append(("restart", names))
    )
    monkeypatch.setattr(
        first_start, "_run_service_hooks", lambda _name, names, **_: done.append(("setup", names))
    )

    first_start.finish_setup(
        phlo_dir=tmp_path, project_name="shop", started=["superset"], restarts=["phlo-api"]
    )

    assert done == [
        ("wait", ["superset"]),
        ("restart", ["phlo-api"]),
        ("wait", ["phlo-api"]),
        ("setup", ["superset"]),
    ]


def test_a_new_service_that_is_only_slow_is_reported_and_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys
) -> None:

    (tmp_path / "docker-compose.yml").write_text(yaml.dump({"services": {"hasura": {}}}))

    class NeverReady:
        def wait_healthy(self, names: list[str], _timeout: float) -> list[str]:
            return names

    hooked: list[list[str]] = []

    monkeypatch.setattr(first_start, "_stack", NeverReady)
    monkeypatch.setattr(first_start, "broken_among", lambda *_args: [])
    monkeypatch.setattr(first_start, "_READY_SECONDS", 0)
    monkeypatch.setattr(
        first_start, "_run_service_hooks", lambda _name, names, **_: hooked.append(names)
    )

    first_start.finish_setup(phlo_dir=tmp_path, project_name="shop", started=["hasura"])

    assert hooked == [[]]
    captured = capsys.readouterr()
    assert "hasura did not answer" in captured.err
    assert "phlo services start" in captured.err


@pytest.mark.parametrize("starts", [True, False])
def test_a_service_beside_the_containers_is_added_and_removed(
    monkeypatch: pytest.MonkeyPatch, tmp_path, starts: bool
) -> None:
    """On a Mac, a language model runs as a process, also in a project with containers."""
    from phlo.cli.commands.services import add as add_module
    from phlo.cli.commands.services import processes
    from phlo.cli.commands.services import remove as remove_module

    models = _service("models")
    models.dev = {"command": ["serve"], "not_in_containers_on": ["darwin"]}

    class Discovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {models.name: models}

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.platform", "darwin")
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / ".gitignore").write_text(SHARED_LAYOUT_MARKER)
    before = yaml.dump({"services": {"enabled": [], "disabled": []}})
    (tmp_path / "phlo.yaml").write_text(before)
    up: set[str] = set()

    def restart(names: list[str]) -> None:
        up.update(names)
        if names and not starts:
            raise click.ClickException("models stopped again.")

    monkeypatch.setattr(processes, "restart", restart)
    monkeypatch.setattr(processes, "running", lambda _root: sorted(up))
    monkeypatch.setattr(processes, "stop", lambda names: up.difference_update(names))
    monkeypatch.setattr(add_module, "ServiceDiscovery", Discovery)
    monkeypatch.setattr(remove_module, "ServiceDiscovery", Discovery)
    monkeypatch.setattr(add_module, "project_volumes", lambda _name: set())
    monkeypatch.setattr(add_module, "remove_new_volumes", lambda *_args: None)
    for module in (add_module, remove_module):
        monkeypatch.setattr(module, "remove_containers", lambda *_args: True)

    def no_container(**given: object) -> None:
        raise AssertionError(f"started in a container: {given}")

    monkeypatch.setattr(add_module, "start_new", no_container)

    added = CliRunner().invoke(add_module.add_cmd, ["models"])
    if not starts:
        assert added.exit_code != 0
        assert "models stopped again" in added.output
        assert (up, (tmp_path / "phlo.yaml").read_text()) == (set(), before)
        return
    assert added.exit_code == 0, added.output
    assert up == {"models"}

    removed = CliRunner().invoke(remove_module.remove_cmd, ["models", "--yes"])
    assert removed.exit_code == 0, removed.output
    assert up == set()
