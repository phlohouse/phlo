"""Contracts of the OpenBao and alerting golden-path demonstrations.

These check the driver's own logic; the live proof is the golden path core part.
"""

import json
import urllib.request
from pathlib import Path

import pytest


@pytest.fixture
def integrations(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import release_integrations_acceptance

    return release_integrations_acceptance


def _config(golden, tmp_path: Path):
    return golden.RunConfig(
        repo_root=tmp_path,
        project_dir=tmp_path / "project",
        wheelhouse=tmp_path / "wheelhouse",
        operator_env=tmp_path / "operator-env",
        project_name="phlo-qa001-test",
    )


def test_receiver_records_posted_alerts(integrations):
    with integrations.AlertReceiver("127.0.0.1") as receiver:
        request = urllib.request.Request(
            receiver.url,
            data=json.dumps({"kind": "check_failed", "run_id": "r1"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 204
        event = receiver.wait_for(lambda item: item.get("run_id") == "r1", 5, "check_failed")
    assert event == {"kind": "check_failed", "run_id": "r1"}


def test_receiver_names_what_arrived_when_the_alert_never_does(integrations):
    golden = integrations.golden
    with (
        integrations.AlertReceiver("127.0.0.1") as receiver,
        pytest.raises(golden.CandidateError, match=r"no check_failed alert .*\[\]"),
    ):
        receiver.wait_for(lambda item: False, 0.1, "check_failed")


def test_only_a_tick_with_alerts_on_counts(integrations, monkeypatch, tmp_path):
    """The sensor also ticks while alerts are off, and then it marks nothing as seen."""
    ticks = [
        {"status": "FAILURE", "timestamp": 101.0},
        {"status": "SKIPPED", "timestamp": 99.0},
    ]
    monkeypatch.setattr(integrations.golden, "service_url", lambda *_args: "http://dagster")
    monkeypatch.setattr(
        integrations.golden,
        "graphql",
        lambda *_args: {
            "data": {"sensorOrError": {"__typename": "Sensor", "sensorState": {"ticks": ticks}}}
        },
    )
    config = _config(integrations.golden, tmp_path)
    assert integrations._sensor_ticks(config, "token", "code", "repository", 100.0) == 0
    ticks.insert(0, {"status": "SKIPPED", "timestamp": 102.0})
    assert integrations._sensor_ticks(config, "token", "code", "repository", 100.0) == 1


def test_alerts_setting_reads_its_url_from_a_secret(integrations, tmp_path):
    golden = integrations.golden
    config = _config(golden, tmp_path)
    config.project_dir.mkdir()
    (config.project_dir / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")

    integrations.enable_alerts(config)

    text = (config.project_dir / "phlo.yaml").read_text(encoding="utf-8")
    assert "alerts:\n  to: ${ALERTS_URL}\n  events: [check_failed, run_failed]\n" in text


def test_cleanup_removes_only_an_openbao_server_this_run_started(
    integrations, tmp_path, monkeypatch
):
    golden = integrations.golden
    config = _config(golden, tmp_path)
    removed: list[list[str]] = []
    monkeypatch.setattr(
        integrations.subprocess, "run", lambda args, **_: removed.append(list(args))
    )

    integrations.cleanup(config)
    assert removed == []

    integrations._STARTED.add(integrations.openbao_container(config))
    integrations.cleanup(config)
    assert removed == [["docker", "rm", "--force", "--volumes", "phlo-qa001-test-openbao"]]
    assert integrations.openbao_container(config) not in integrations._STARTED


def test_openbao_image_is_pinned_by_digest(integrations):
    assert "@sha256:" in integrations.OPENBAO_IMAGE


def test_core_part_alerts_while_the_lake_is_writable_and_moves_secrets_last(integrations, tmp_path):
    golden = integrations.golden
    journey = golden._CandidateJourney(
        _config(golden, tmp_path), {}, tmp_path / "bom.json", part="core"
    )
    journey.qualification = lambda: "artifact"
    ids = [step[0] for step in journey.steps()]
    # Maintenance points Nessie's S3 endpoint at the host, so container writes
    # (the rejected WAP run the alert needs) must come before it.
    assert ids.index("api_access_matrix") + 1 == ids.index("alert_delivery")
    assert ids.index("alert_delivery") + 1 == ids.index("plan_first_maintenance")
    assert ids.index("row_query_final") + 1 == ids.index("openbao_secret_provider")
    assert ids[-1] == "support_boundary_consistency"
