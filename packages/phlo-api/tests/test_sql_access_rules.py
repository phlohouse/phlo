"""Behavioral rules for API SQL access policy table matching and authorization checks."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from phlo.security.access_policy import AccessPolicies, TableAccessPolicy
from phlo.security.reader import Reader

from phlo_api import access_sql, sql_access


def test_hidden_from_checks_schema_qualified_policies(monkeypatch) -> None:
    policies = AccessPolicies(
        tables=[
            TableAccessPolicy(
                table="marts.customers",
                roles=["analyst"],
                column_masks={"email": "'***'"},
            ),
        ]
    )
    monkeypatch.setattr(sql_access, "project_policies", lambda: policies)
    analyst = Reader(
        names=frozenset({"alice"}), roles=frozenset({"analyst"}), working_as=frozenset()
    )
    admin = Reader(names=frozenset({"bob"}), roles=frozenset({"admin"}), working_as=frozenset())
    assert sql_access.hidden_from(analyst, "marts.customers") is True
    assert sql_access.hidden_from(analyst, "marts.public_items") is False
    assert sql_access.hidden_from(admin, "marts.customers") is False


def test_answer_rows_sets_has_more_false_and_access_of_rejects_missing_actor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty = access_sql.answer_rows(None)
    assert empty == {"columns": [], "rows": [], "has_more": False}

    monkeypatch.setattr(sql_access, "get_request_principal", lambda _req: None)
    with pytest.raises(sql_access.BackendUnavailableError, match="Authorization is unavailable"):
        sql_access.access_of(SimpleNamespace(), "dev")  # type: ignore[arg-type]  # reason: fake request for actor-missing guard
