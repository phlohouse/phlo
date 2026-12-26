"""Results of checks do not show rows to people who could not read them in the table."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from phlo.security.access_policy import parse_access_policies
from phlo.security.reader import Reader

from phlo_api import check_details, sql_access
from phlo_api.api import v1_assets
from phlo_api.api.v1_assets import CheckExecution, CheckMetadata

DETAILS: list[tuple[str, Any]] = [
    ("failed_count", 2),
    ("email_unique_threshold", 0.5),
    ("partition_key", "2026-12-26"),
    ("sample", [{"email": "ann@x.com"}]),
    ("error", "ann@x.com is not allowed"),
    ("email_minimum_value", "ann@x.com"),
    ("biggest_salary", 90000),
    ("last_count", "ann@x.com"),
]


def _execution() -> CheckExecution:
    metadata = [CheckMetadata.model_construct(label=label, value=value) for label, value in DETAILS]
    return CheckExecution.model_construct(metadata=metadata)


def _shown(relation: str | None = "raw.people") -> list[str]:
    [seen] = v1_assets.for_caller(SimpleNamespace(), "dev", relation, [_execution()])
    return [item.label for item in seen.metadata]


@pytest.fixture
def rules(monkeypatch: pytest.MonkeyPatch):
    """Say whether the caller may query, and what is hidden from them."""

    def say(*, may_query: bool, hidden: str | None = None) -> None:
        entry = {"table": hidden, "except_roles": ["admin"], "column_masks": {"email": "'*'"}}
        policies = parse_access_policies({"access_policies": [entry]}) if hidden else None
        analyst = Reader(frozenset({"ann"}), frozenset({"analyst"}), frozenset({"analyst"}))
        monkeypatch.setattr(sql_access, "project_policies", lambda: policies)
        monkeypatch.setattr(check_details, "reader_of", lambda _request: analyst)
        monkeypatch.setattr(check_details, "get_authorization_backend", object)
        monkeypatch.setattr(
            check_details, "access_of", lambda *_: SimpleNamespace(may=lambda *_: may_query)
        )

    return say


def test_someone_who_may_read_the_table_sees_everything(rules) -> None:
    rules(may_query=True, hidden="raw.other")
    assert _shown() == [label for label, _ in DETAILS]


@pytest.mark.parametrize(
    ("may_query", "hidden", "relation"),
    [
        (False, None, "raw.people"),
        (True, "raw.people", "raw.people"),
        (True, "raw.people", "lake.raw.people"),
        (True, None, None),
    ],
)
def test_others_see_counts_and_no_values(rules, may_query, hidden, relation) -> None:
    rules(may_query=may_query, hidden=hidden)
    assert _shown(relation) == ["failed_count", "email_unique_threshold", "partition_key"]
