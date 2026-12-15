"""`phlo services init --secure` and the advisor's severity in hardened projects (#1536)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from phlo.security.advisor import AdvisorContext, AdvisorState


def _context(*, env=None, ports=None, regulated=False) -> AdvisorContext:
    return AdvisorContext(
        project_root=Path(),
        phlo_dir=Path(".phlo"),
        services=frozenset({"trino"}),
        compose={},
        env=env or {},
        exposed_ports=ports or {},
        regulated=regulated,
        project={},
        secrets_path=Path(".phlo/secrets/.env"),
    )


@pytest.mark.parametrize(
    ("context", "state"),
    [
        (_context(), AdvisorState.INFO),
        (_context(env={"PHLO_ENVIRONMENT": "dev"}), AdvisorState.INFO),
        (_context(regulated=True), AdvisorState.WARN),
        (_context(env={"PHLO_ENVIRONMENT": "production"}), AdvisorState.WARN),
        (_context(ports={"trino": ("0.0.0.0:8080",)}), AdvisorState.WARN),
    ],
)
def test_a_security_gap_warns_where_hardening_is_expected(
    context: AdvisorContext, state: AdvisorState
) -> None:
    assert context.severity_for_gap() is state


def test_open_trino_warns_in_a_regulated_project() -> None:
    from phlo_trino.security_advisor import TrinoSecurityAdvisor

    loopback = {c.id: c.state for c in TrinoSecurityAdvisor().advise(_context())}
    regulated = {c.id: c.state for c in TrinoSecurityAdvisor().advise(_context(regulated=True))}

    assert loopback["trino.authentication"] is AdvisorState.INFO
    assert loopback["trino.https"] is AdvisorState.INFO
    assert regulated["trino.authentication"] is AdvisorState.WARN
    assert regulated["trino.https"] is AdvisorState.WARN


def test_secure_turns_on_the_hardened_set(tmp_path: Path, monkeypatch) -> None:
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--secure", "--no-dev"])

    assert result.exit_code == 0, result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert config["tls"]["enabled"] is True
    assert config["query_auth"]["enabled"] is True
    assert config["trino"]["audit_log"] is True
    assert config["env"]["MINIO_AUTO_ENCRYPTION"] == "on"
    assert "Still your choice: access_policies" in result.output


def test_secure_keeps_settings_the_project_already_chose(tmp_path: Path, monkeypatch) -> None:
    from phlo.cli.commands.services.init import init_cmd

    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(
        "name: demo\nenv:\n  MINIO_AUTO_ENCRYPTION: 'off'\ntrino:\n  audit_log:\n    retention_days: 30\n"
    )
    result = CliRunner().invoke(init_cmd, ["--secure", "--no-dev"])

    assert result.exit_code == 0, result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert config["env"]["MINIO_AUTO_ENCRYPTION"] == "off"
    assert config["trino"]["audit_log"] == {"retention_days": 30}
