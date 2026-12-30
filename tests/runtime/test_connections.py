"""Named connections: ``connections:`` in phlo.yaml, resolved through installed connection types."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from click.testing import CliRunner

from phlo.capabilities import ConnectionTypeSpec
from phlo.capabilities.connection_types import (
    Connection,
    ConnectionUnavailable,
    check_settings,
)
from phlo.capabilities.registry import clear_capabilities, get_capability_registry
from phlo.cli.commands.connections import connections_group
from phlo.config_schema import ProjectConfig
from phlo.connections import (
    ConnectionsConfigError,
    configured_connections,
    probe,
    resolve_connection,
    sling_connection,
    sqlalchemy_engine,
)

if TYPE_CHECKING:
    from pathlib import Path


class FakeType:
    """A connection type that needs ``host`` and ``token`` and records what it was asked."""

    def __init__(
        self, *, fail_probe: BaseException | None = None, fail_sling: BaseException | None = None
    ) -> None:
        self.fail_probe = fail_probe
        self.fail_sling = fail_sling

    def check(self, connection: Connection) -> None:
        check_settings(connection, required=("host",), one_of=(("token", "password"),))

    def sling_connection(self, connection: Connection) -> dict[str, Any]:
        if self.fail_sling is not None:
            raise self.fail_sling
        return {"type": "fake", "host": connection.require("host"), "use_bulk": True}

    def sqlalchemy_engine(self, connection: Connection) -> Any:
        return ("engine", connection.require("host"))

    def probe(self, connection: Connection) -> str:
        if self.fail_probe is not None:
            raise self.fail_probe
        return f"fake {connection.require('host')}"


@pytest.fixture(autouse=True)
def isolated_registry():
    previous = get_capability_registry().list("connection_type")
    clear_capabilities("connection_type")
    yield
    clear_capabilities("connection_type")
    for spec in previous:
        get_capability_registry().register("connection_type", spec)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def configure(project: Path, connections: dict[str, Any]) -> None:
    (project / "phlo.yaml").write_text(
        yaml.safe_dump({"name": "t", "connections": connections}), encoding="utf-8"
    )


def install(provider: Any = None) -> None:
    get_capability_registry().register(
        "connection_type", ConnectionTypeSpec(name="fake", provider=provider or FakeType())
    )


def test_config_keeps_type_sling_and_settings_apart() -> None:
    config = ProjectConfig.model_validate(
        {
            "connections": {
                "warehouse": {
                    "type": "fake",
                    "host": "h",
                    "token": "${T}",
                    "sling": {"use_bulk": False},
                }
            }
        }
    )
    entry = config.connections["warehouse"]
    assert entry.type == "fake"
    assert entry.sling == {"use_bulk": False}
    assert entry.settings() == {"host": "h", "token": "${T}"}


@pytest.mark.parametrize(
    "connections",
    [
        {"Warehouse": {"type": "fake"}},
        {"phlo_postgres": {"type": "fake"}},
        {"warehouse": {"host": "h"}},
        {"warehouse": {"type": "Bad Type"}},
    ],
)
def test_config_refuses_bad_names_and_types(connections: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        ProjectConfig.model_validate({"connections": connections})


def test_no_phlo_yaml_means_no_connections(project: Path) -> None:
    assert configured_connections(project) == {}


def test_resolve_expands_secrets_and_lays_sling_settings_over_the_type(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install()
    monkeypatch.setenv("WAREHOUSE_TOKEN", "s3cret")
    configure(
        project,
        {
            "warehouse": {
                "type": "fake",
                "host": "db.example",
                "token": "${WAREHOUSE_TOKEN}",
                "sling": {"use_bulk": False},
            }
        },
    )
    resolved = resolve_connection("WAREHOUSE")
    assert resolved.name == "warehouse"
    assert resolved.connection.settings["token"] == "s3cret"
    assert sling_connection("warehouse") == {
        "type": "fake",
        "host": "db.example",
        "use_bulk": False,
    }
    assert sqlalchemy_engine("warehouse") == ("engine", "db.example")
    assert probe("warehouse") == "fake db.example"


def test_unknown_name_lists_what_is_configured(project: Path) -> None:
    install()
    configure(project, {"warehouse": {"type": "fake", "host": "h", "token": "t"}})
    with pytest.raises(ConnectionsConfigError, match="configured: warehouse"):
        resolve_connection("lake")


def test_uninstalled_type_names_the_package(project: Path) -> None:
    configure(project, {"warehouse": {"type": "snowflake", "account": "a"}})
    get_capability_registry().register(
        "connection_type", ConnectionTypeSpec(name="other", provider=FakeType())
    )
    with pytest.raises(ConnectionsConfigError, match="phlo-snowflake"):
        resolve_connection("warehouse")


def test_missing_secret_says_how_to_set_it(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    install()
    monkeypatch.delenv("NOT_SET_ANYWHERE", raising=False)
    configure(project, {"warehouse": {"type": "fake", "host": "h", "token": "${NOT_SET_ANYWHERE}"}})
    with pytest.raises(ConnectionsConfigError, match="phlo secrets set NOT_SET_ANYWHERE"):
        resolve_connection("warehouse")


def test_type_check_failures_name_the_connection_not_the_value(project: Path) -> None:
    install()
    configure(
        project,
        {"warehouse": {"type": "fake", "host": "h", "token": "t1", "password": "hunter2"}},
    )
    with pytest.raises(ConnectionsConfigError) as caught:
        resolve_connection("warehouse")
    message = str(caught.value)
    assert message.startswith("connections.warehouse (fake): set only one of token or password")
    assert "hunter2" not in message and "t1" not in message


def test_probe_reports_driver_errors_as_unavailable(project: Path) -> None:
    install(FakeType(fail_probe=OSError("connection refused\nstack trace")))
    configure(project, {"warehouse": {"type": "fake", "host": "h", "token": "t"}})
    with pytest.raises(ConnectionUnavailable, match=r"OSError: connection refused$"):
        probe("warehouse")


def test_sling_sign_in_failures_are_configuration_errors_with_the_reason(
    project: Path,
) -> None:
    install(FakeType(fail_sling=OSError("token endpoint refused\ndetail")))
    configure(project, {"warehouse": {"type": "fake", "host": "h", "token": "t"}})
    with pytest.raises(ConnectionsConfigError) as caught:
        sling_connection("warehouse")
    assert str(caught.value) == (
        "connections.warehouse: cannot prepare the Sling connection: "
        "OSError: token endpoint refused"
    )


def test_probe_passes_unavailable_through(project: Path) -> None:
    install(FakeType(fail_probe=ConnectionUnavailable("no dialect")))
    configure(project, {"warehouse": {"type": "fake", "host": "h", "token": "t"}})
    with pytest.raises(ConnectionUnavailable, match="^no dialect$"):
        probe("warehouse")


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"host": "h", "token": "t", "port": 1}, "unknown setting(s) port"),
        ({"token": "t"}, "missing setting(s) host"),
        ({"host": "h"}, "set one of token or password"),
        ({"host": "h", "token": "", "password": "p"}, None),
    ],
)
def test_check_settings(settings: dict[str, Any], message: str | None) -> None:
    connection = Connection(name="c", type="fake", settings=settings)
    if message is None:
        FakeType().check(connection)
        return
    with pytest.raises(ValueError) as caught:
        FakeType().check(connection)
    assert str(caught.value).startswith(message)


def test_require_names_the_missing_key() -> None:
    with pytest.raises(ValueError, match="^host is required$"):
        Connection(name="c", type="fake").require("host")


def test_cli_list_shows_each_connection_and_fails_on_a_broken_one(project: Path) -> None:
    install()
    configure(
        project,
        {
            "good": {"type": "fake", "host": "h", "token": "t"},
            "bad": {"type": "fake", "token": "t"},
        },
    )
    result = CliRunner().invoke(connections_group, ["list", "--json"])
    assert result.exit_code == 1
    rows = {row["name"]: row for row in json.loads(result.output)["data"]["connections"]}
    assert rows["good"] == {"name": "good", "type": "fake", "status": "ok"}
    assert rows["bad"]["status"] == "error"
    assert "missing setting(s) host" in rows["bad"]["error"]


def test_cli_list_with_nothing_configured(project: Path) -> None:
    configure(project, {})
    result = CliRunner().invoke(connections_group, ["list"])
    assert result.exit_code == 0
    assert "No connections are configured" in result.output


def test_cli_test_local_reports_reachable_and_unreachable(project: Path) -> None:
    install()
    configure(project, {"warehouse": {"type": "fake", "host": "h", "token": "t"}})
    result = CliRunner().invoke(connections_group, ["test", "warehouse", "--local"])
    assert result.exit_code == 0
    assert result.output.strip() == "warehouse: reachable: fake h"

    clear_capabilities("connection_type")
    install(FakeType(fail_probe=OSError("refused")))
    result = CliRunner().invoke(connections_group, ["test", "warehouse", "--local", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["reason_code"] == "unreachable"


def test_cli_test_runs_in_the_orchestrator_when_one_is_running(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_run(command: list[str]) -> int:
        calls.append(command)
        return 0

    monkeypatch.setattr("phlo.cli.commands.exports.run_in_orchestrator", fake_run)
    result = CliRunner().invoke(connections_group, ["test", "warehouse"])
    assert result.exit_code == 0
    assert calls == [["phlo", "connections", "test", "warehouse", "--local"]]
