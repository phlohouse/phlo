"""Tests `phlo branch diff`: classifying Nessie diff entries into added,
modified and deleted tables and rendering them as JSON or a table."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest
import requests
from click.testing import CliRunner
from rich.console import Console

from phlo_nessie import cli_branch

TABLE = {"type": "ICEBERG_TABLE", "id": "content"}
# What Nessie answers for feature -> main: "from" is feature's side.
DIFF_ENTRIES = [
    {"key": {"elements": ["raw", "orders"]}, "from": TABLE, "to": None},
    {"key": {"elements": ["raw", "customers"]}, "from": TABLE, "to": TABLE},
    {"key": {"elements": ["staging", "legacy"]}, "from": None, "to": TABLE},
    {"key": {"elements": ["staging"]}, "from": {"type": "NAMESPACE"}, "to": None},
    {"key": {"elements": ["raw", "ignored"]}, "from": None, "to": None},
]


class _Response:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self._status = status

    def raise_for_status(self) -> None:
        if self._status >= 400:
            raise requests.HTTPError(f"{self._status} error")

    def json(self) -> dict:
        return self._payload


@pytest.fixture
def nessie(monkeypatch):
    """Serve references and diffs from an in-memory Nessie and capture console output."""
    state = SimpleNamespace(
        refs=["feature", "main"],
        diffs=DIFF_ENTRIES,
        status=200,
        requested=[],
        params=[],
        pages=[],
        wrap_refs=False,
        list_error=None,
    )

    def list_references():
        if state.list_error:
            raise state.list_error
        refs = [SimpleNamespace(name=name) for name in state.refs]
        return SimpleNamespace(references=refs) if state.wrap_refs else refs

    def get(url: str, *, params: dict, timeout: int, **_kwargs):
        state.requested.append(url)
        state.params.append(params)
        if state.pages:
            return _Response(state.pages.pop(0), state.status)
        return _Response({"diffs": state.diffs}, state.status)

    output = io.StringIO()
    monkeypatch.setattr(
        cli_branch, "get_nessie_client", lambda: SimpleNamespace(list_references=list_references)
    )
    monkeypatch.setattr(
        cli_branch,
        "get_nessie_settings",
        lambda: SimpleNamespace(
            nessie_host="nessie",
            nessie_port=19120,
            nessie_scheme=lambda: "http",
            nessie_verify=lambda: True,
        ),
    )
    monkeypatch.setattr(cli_branch.requests, "get", get)
    monkeypatch.setattr(cli_branch, "console", Console(file=output, width=200, color_system=None))
    state.console = output
    return state


def _invoke(*args: str):
    return CliRunner().invoke(cli_branch.branch, ["diff", *args])


def test_json_output_classifies_added_modified_and_deleted_tables(nessie) -> None:
    result = _invoke("feature", "main", "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {
        "added_tables": ["raw.orders"],
        "modified_tables": ["raw.customers"],
        "deleted_tables": ["staging.legacy"],
    }
    assert nessie.requested == ["http://nessie:19120/api/v2/trees/feature/diff/main"]
    assert "Differences:" not in nessie.console.getvalue()


def test_table_output_lists_each_difference_by_type(nessie) -> None:
    result = _invoke("feature", "main")

    assert result.exit_code == 0, result.output
    assert "Branch Differences" in nessie.console.getvalue()
    rows = [
        line.strip("│ ").split("│")
        for line in nessie.console.getvalue().splitlines()
        if line.startswith("│")
    ]
    assert [[cell.strip() for cell in row] for row in rows] == [
        ["Added Tables", "raw.orders"],
        ["Modified Tables", "raw.customers"],
        ["Deleted Tables", "staging.legacy"],
    ]


def test_target_branch_defaults_to_main(nessie) -> None:
    nessie.wrap_refs = True

    result = _invoke("feature", "--json")

    assert result.exit_code == 0, result.output
    assert nessie.requested == ["http://nessie:19120/api/v2/trees/feature/diff/main"]


def test_reports_no_differences_for_identical_branches(nessie) -> None:
    nessie.diffs = []

    result = _invoke("feature", "main")

    assert result.exit_code == 0
    assert "No differences found" in nessie.console.getvalue()
    assert "Branch Differences" not in nessie.console.getvalue()


def test_json_output_for_identical_branches_is_empty_lists(nessie) -> None:
    nessie.diffs = []

    result = _invoke("feature", "main", "--json")

    assert json.loads(result.output) == {
        "added_tables": [],
        "modified_tables": [],
        "deleted_tables": [],
    }


def test_every_page_of_differences_is_read(nessie) -> None:
    nessie.pages = [
        {"diffs": DIFF_ENTRIES[:1], "hasMore": True, "token": "next"},
        {"diffs": DIFF_ENTRIES[1:2], "hasMore": False},
    ]

    result = _invoke("feature", "main", "--json")

    assert json.loads(result.output) == {
        "added_tables": ["raw.orders"],
        "modified_tables": ["raw.customers"],
        "deleted_tables": [],
    }
    assert nessie.params == [{}, {"page-token": "next"}]


def test_a_branch_name_with_a_slash_stays_one_path_segment(nessie) -> None:
    nessie.refs = ["feature/orders", "main"]

    result = _invoke("feature/orders", "main", "--json")

    assert result.exit_code == 0, result.output
    assert nessie.requested == ["http://nessie:19120/api/v2/trees/feature%2Forders/diff/main"]


def test_a_refused_diff_is_an_error_not_an_empty_comparison(nessie) -> None:
    nessie.status = 404

    result = _invoke("feature", "main")

    assert result.exit_code == 1
    assert "could not compare branches" in result.output
    assert "No differences found" not in nessie.console.getvalue()


@pytest.mark.parametrize("refs", [["main"], ["feature"], []])
def test_missing_branch_is_a_user_error(nessie, refs) -> None:
    nessie.refs = refs

    result = _invoke("feature", "main")

    assert result.exit_code != 0
    assert "one or both branches were not found" in result.output
    assert nessie.requested == []


def test_client_failure_is_reported_as_a_comparison_error(nessie) -> None:
    nessie.list_error = ConnectionError("nessie down")

    result = _invoke("feature", "main")

    assert result.exit_code != 0
    assert "could not compare branches" in result.output
    assert nessie.requested == []
