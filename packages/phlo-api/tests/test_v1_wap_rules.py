"""Edge-case contracts for the WAP HTTP API helpers.

Covers missing run IDs, Nessie reference pagination completeness, and
preserving non-awaiting reports when overlaying approval decisions.
"""

from __future__ import annotations

import asyncio

import pytest
from phlo_nessie.table_branches import NessieBranches

from phlo_api.api import v1_wap


@pytest.mark.parametrize("bad_run_id", [None, "", 123])
def test_verified_run_returns_none_for_missing_or_non_string_run_id(bad_run_id) -> None:
    row = {
        "runId": bad_run_id,
        "tags": [{"key": "phlo/run_id", "value": "r1"}],
    }
    assert v1_wap._publication_ref(row) is None


def test_nessie_references_reports_completeness_from_has_more(monkeypatch) -> None:
    payloads = [
        {"references": [{"name": "main", "type": "BRANCH", "hash": "h1"}], "hasMore": False},
        {"references": [{"name": "main", "type": "BRANCH", "hash": "h1"}]},
        {"references": [{"name": "main", "type": "BRANCH", "hash": "h1"}], "hasMore": True},
        {"references": [{"name": "weird", "type": "UNKNOWN", "hash": "h1"}]},
    ]
    expected_complete = [True, True, False, False]

    for payload, want_complete in zip(payloads, expected_complete, strict=True):

        async def _fake_nessie(method: str, path: str, _p=payload, **kwargs):
            return _p

        monkeypatch.setattr(NessieBranches, "_ask", staticmethod(_fake_nessie))
        refs, complete = asyncio.run(v1_wap._references())
        assert complete is want_complete
        if want_complete:
            assert refs == {"main": "h1"}


def test_with_approval_decision_returns_non_awaiting_report_unchanged(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    report = {"status": "promoted", "run_id": "r1"}
    assert v1_wap._decided("r1", report) == report
    assert v1_wap._decided("r1", None) is None


def test_nessie_references_rejects_duplicate_branch_names(monkeypatch) -> None:
    async def _fake_nessie(method: str, path: str, **kwargs):
        return {
            "references": [
                {"name": "main", "type": "BRANCH", "hash": "h1"},
                {"name": "main", "type": "BRANCH", "hash": "h2"},
            ]
        }

    monkeypatch.setattr(NessieBranches, "_ask", staticmethod(_fake_nessie))
    refs, complete = asyncio.run(v1_wap._references())
    assert refs == {}
    assert complete is False


def test_nessie_references_rejects_malformed_rows_and_inconsistent_observation(
    monkeypatch,
) -> None:
    from phlo_api.errors import BadGatewayError

    for bad_payload in (
        {"references": "not-a-list"},
        {"references": [{"name": 123, "type": "BRANCH", "hash": "h1"}]},
        {"references": [{"name": "main", "type": "BRANCH", "hash": None}]},
    ):

        async def _fake(method: str, path: str, _p=bad_payload, **kwargs):
            return _p

        monkeypatch.setattr(NessieBranches, "_ask", staticmethod(_fake))
        refs, complete = asyncio.run(v1_wap._references())
        assert refs == {}
        assert complete is False

    bad_row = {
        "runId": "dag-1",
        "repositoryOrigin": {"repositoryLocationName": "prod_loc"},
        "tags": [
            {"key": "phlo/wap_branch", "value": "pipeline-run-bad"},
            {"key": "phlo/run_id", "value": "../escape"},
        ],
    }
    with pytest.raises(BadGatewayError, match="inconsistent launch identity"):
        asyncio.run(v1_wap._observation(bad_row, "prod_loc", {}, True, "main"))
