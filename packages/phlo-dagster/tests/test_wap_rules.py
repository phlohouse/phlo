"""Behavioral contracts for Dagster WAP endpoint auth, schedule dedup, selection and sensors."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo_dagster import wap_endpoint, wap_schedules, wap_selection, wap_sensors


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Bearer secret-token", "secret-token"),
        ("Bearer ", None),
        ("", None),
    ],
)
def test_resolve_wap_access_token_strips_bearer_from_gateway(
    monkeypatch, header: str, expected: str | None
) -> None:
    monkeypatch.setattr(
        "phlo.infrastructure.sign_in.gateway_auth_headers",
        lambda url: {"Authorization": header} if header else {},
    )
    config = SimpleNamespace(dagster_url=None)
    assert wap_endpoint.resolve_wap_access_token(config, "http://localhost:3000", None) == expected


def test_schedule_duplicate_message_mentions_partition_only_when_present(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: SimpleNamespace(enabled=True, strategy="branch"),
    )
    monkeypatch.setattr(
        wap_schedules,
        "_enqueue",
        lambda queue, trigger, asset_keys, partition_key, partitioned_keys: SimpleNamespace(
            logical_run_id="other-run"
        ),
    )
    trigger = wap_schedules.WapTrigger(kind="cron", name="daily", occurrence="2026-12-01")
    with_part = wap_schedules.launch_unattended_wap(
        trigger, asset_keys=["orders"], partition_key="2026-12-01"
    )
    without_part = wap_schedules.launch_unattended_wap(
        trigger, asset_keys=["orders"], partition_key=None
    )
    assert "and partition 2026-12-01" in with_part
    assert "and partition" not in without_part


def test_resolve_selection_from_nodes_filters_by_repository() -> None:
    nodes = [
        {
            "isMaterializable": True,
            "jobNames": ["wap_job"],
            "assetKey": {"path": ["orders"]},
            "repository": {"name": "repo_a", "location": {"name": "loc_a"}},
        },
        {
            "isMaterializable": True,
            "jobNames": ["wap_job"],
            "assetKey": {"path": ["events"]},
            "repository": {"name": "repo_b", "location": {"name": "loc_a"}},
        },
    ]
    selected = wap_selection.resolve_selection_from_nodes(
        nodes,
        "orders",
        job_name="wap_job",
        location="loc_a",
        repository="repo_a",
    )
    assert selected.keys == ("orders",)

    with pytest.raises(wap_selection.WapSelectionError):
        wap_selection.resolve_selection_from_nodes(
            nodes,
            "events",
            job_name="wap_job",
            location="loc_a",
            repository="repo_a",
        )


def test_dagster_wap_run_store_check_records_defaults_blocking_to_true() -> None:
    evaluation = SimpleNamespace(passed=False, severity="error", metadata={})
    event = SimpleNamespace(
        storage_id=42,
        asset_check_evaluation=evaluation,
    )

    class FakeInstance:
        def get_records_for_run(self, run_id: str, of_type=None):
            return SimpleNamespace(records=[SimpleNamespace(event_log_entry=event, storage_id=42)])

    store = wap_sensors.DagsterWapRunStore(FakeInstance())
    records = store.check_records("run-1")
    assert records is not None
    assert len(records) == 1
    assert records[0]["blocking"] is True
    assert records[0]["passed"] is False
