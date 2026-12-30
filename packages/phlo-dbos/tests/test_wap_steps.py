"""Behavioral check that DBOS records failed staging requests."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.wap_evidence import WapEvidence

from phlo_dbos import wap

if TYPE_CHECKING:
    from pathlib import Path


def test_could_not_stage_records_failed_request_report(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    launch = {"launch_id": "abc123", "plan": {"wap_run_id": "request-abc123"}}
    lid = wap.logical_run_id(launch)
    assert lid == "request-abc123"
    wap.could_not_stage(launch, RuntimeError("catalogue offline"))
    report = WapEvidence(tmp_path).read_report("request-abc123")
    assert report is not None
    assert report["status"] in {"launch_rejected", "launch_failed", "failed"}
    assert "catalogue offline" in str(report.get("launch_error") or "")


def test_moment_line_must_wait_check_blocking_and_evidence_observed_at(
    monkeypatch, tmp_path: Path
) -> None:
    from datetime import UTC, datetime

    from phlo.orchestrators.wap.launch import WAP_RUN_ID_TAG

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    # _moment handles None and epoch seconds.
    assert wap._moment(None) is None
    assert wap._moment(0.0) == datetime(1970, 1, 1, tzinfo=UTC)

    # Line.must_wait only blocks on earlier unfinished launches WITHOUT WAP_RUN_ID_TAG.
    runs_plan = [{"units": [{"assets": ["orders"]}]}]
    earlier_untagged = {
        "launch_id": "l1",
        "created_at": 100.0,
        "plan": {"runs": runs_plan, "tags": {}},
    }
    earlier_tagged = {
        "launch_id": "l2",
        "created_at": 100.0,
        "plan": {"runs": runs_plan, "tags": {WAP_RUN_ID_TAG: "dbos-l2"}},
    }
    current = {
        "launch_id": "l3",
        "created_at": 200.0,
        "plan": {"runs": runs_plan, "tags": {}},
    }
    assert wap.Line([earlier_untagged, current]).must_wait(current) is True
    assert wap.Line([earlier_tagged, current]).must_wait(current) is False

    # Warning check has blocking=False even if raw blocking=True.
    class FakeStore:
        def launch(self, run_id: str) -> dict:
            return {"launch_id": run_id}

        def assets_of(self, run_id: str) -> list[dict]:
            return [
                {
                    "run_id": run_id,
                    "asset": "orders",
                    "result": {
                        "checks": [
                            {
                                "name": "c_warn",
                                "passed": False,
                                "severity": "warn",
                                "blocking": True,
                            },
                            {
                                "name": "c_err",
                                "passed": False,
                                "severity": "error",
                                "blocking": True,
                            },
                        ]
                    },
                }
            ]

    store = wap.DbosWapRunStore(FakeStore())
    records = store.check_records("r1")
    assert records is not None
    by_sev = {r["severity"]: r["blocking"] for r in records}
    assert by_sev == {"warn": False, "error": True}


def test_dbos_check_records_preserves_candidate_dict() -> None:
    class FakeStore:
        def launch(self, run_id: str) -> dict:
            return {"launch_id": run_id}

        def assets_of(self, run_id: str) -> list[dict]:
            return [
                {
                    "run_id": run_id,
                    "asset": "orders",
                    "result": {
                        "checks": [
                            {
                                "name": "c1",
                                "passed": True,
                                "severity": "error",
                                "candidate": {"ref": "pipeline-run-r1", "hash": "abc"},
                            }
                        ]
                    },
                }
            ]

    records = wap.DbosWapRunStore(FakeStore()).check_records("r1")
    assert records is not None
    assert records[0]["candidate"] == {"ref": "pipeline-run-r1", "hash": "abc"}
