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


def test_an_allow_list_counts_here_as_in_the_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    policies = AccessPolicies(
        tables=[], allow_lists=[{"users": ["alice"], "tables": ["marts.customers"]}]
    )
    monkeypatch.setattr(sql_access, "project_policies", lambda: policies)
    monkeypatch.setattr(sql_access, "allows_on_table", lambda *_, **__: True)
    monkeypatch.setattr(sql_access, "allows", lambda *_, **__: True)
    monkeypatch.setattr(sql_access, "_some_rule", lambda *_: False)

    def access(name: str) -> sql_access.DataAccess:
        someone = SimpleNamespace(roles=("admin",))
        return sql_access.DataAccess(
            someone,  # type: ignore[arg-type]  # reason: only the roles are read
            "local",
            None,  # type: ignore[arg-type]  # reason: the rules are replaced above
            None,  # type: ignore[arg-type]  # reason: the rules are replaced above
            held=("admin",),
            names=frozenset({name}),
        )

    alice, bob = access("alice"), access("bob")
    assert alice.may(sql_access.QUERY, "marts.customers")
    assert not alice.may(sql_access.QUERY, "marts.orders")
    assert not alice.may(sql_access.WRITE, "marts.customers")
    assert not alice.may_everywhere(sql_access.QUERY)
    assert bob.may(sql_access.WRITE, "marts.orders")
    assert bob.may_everywhere(sql_access.QUERY)
