"""Starting services are probed every second, so dependants start once they are ready.

Docker probes a container at ``interval`` unless it is inside its start
period, where ``start_interval`` applies. A service that declared a 30 s
interval was reported healthy up to 30 s after it was ready, and every
service that waits on it with ``condition: service_healthy`` waited too.
"""

from __future__ import annotations

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.main import cli
from phlo.plugins.compose.generator import (
    DEFAULT_HEALTH_START_PERIOD,
    STARTING_HEALTH_INTERVAL,
    _poll_health_quickly_while_starting,
)


def test_service_without_start_period_gets_a_short_one_with_fast_probes() -> None:
    config = {"healthcheck": {"test": ["CMD", "pg_isready"], "interval": "10s", "retries": 10}}

    _poll_health_quickly_while_starting(config)

    assert config["healthcheck"] == {
        "test": ["CMD", "pg_isready"],
        "interval": "10s",
        "retries": 10,
        "start_period": DEFAULT_HEALTH_START_PERIOD,
        "start_interval": STARTING_HEALTH_INTERVAL,
    }


def test_the_service_definitions_own_healthcheck_is_not_changed() -> None:
    declared = {"test": ["CMD", "pg_isready"], "interval": "10s"}
    config = {"healthcheck": declared}

    _poll_health_quickly_while_starting(config)

    assert declared == {"test": ["CMD", "pg_isready"], "interval": "10s"}
    assert config["healthcheck"]["start_interval"] == STARTING_HEALTH_INTERVAL


def test_declared_values_are_kept() -> None:
    healthcheck = {
        "test": ["CMD", "true"],
        "interval": "30s",
        "start_period": "90s",
        "start_interval": "2s",
    }
    config = {"healthcheck": dict(healthcheck)}

    _poll_health_quickly_while_starting(config)

    assert config["healthcheck"] == healthcheck


@pytest.mark.parametrize(
    "healthcheck",
    [{"disable": True}, {"test": ["NONE"]}, {"test": []}, None],
)
def test_disabled_or_missing_healthchecks_are_left_alone(healthcheck) -> None:
    config = {} if healthcheck is None else {"healthcheck": dict(healthcheck)}
    before = yaml.safe_dump(config)

    _poll_health_quickly_while_starting(config)

    assert yaml.safe_dump(config) == before


def test_every_rendered_healthcheck_probes_quickly_while_starting(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("name: library\n", encoding="utf-8")
    result = CliRunner().invoke(cli, ["services", "init", "--no-dev", "--force"])
    assert result.exit_code == 0, result.output

    services = yaml.safe_load((tmp_path / ".phlo" / "docker-compose.yml").read_text())["services"]
    checked = {
        name: service["healthcheck"]
        for name, service in services.items()
        if isinstance(service.get("healthcheck"), dict)
        and not service["healthcheck"].get("disable")
    }
    assert {"postgres", "phlo-api", "dagster", "dagster-code"} <= set(checked)
    slow = {
        name: healthcheck
        for name, healthcheck in checked.items()
        if "start_interval" not in healthcheck or "start_period" not in healthcheck
    }
    assert slow == {}
