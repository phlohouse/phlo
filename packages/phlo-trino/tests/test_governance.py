"""Tests for Trino governance SQL rendering.

Every statement must quote each qualified table name segment individually so
GRANT, REVOKE, and SHOW GRANTS apply to exactly the parsed
catalog.schema.table and nothing else.
"""

from __future__ import annotations

import pytest
from phlo.capabilities.interfaces import AccessPolicy

from phlo_trino.governance import TrinoGovernanceBackend


class _FakeTrino:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def execute(self, query: str):
        self.queries.append(query)
        return []


def test_list_policies_quotes_each_table_name_segment() -> None:
    trino = _FakeTrino()
    backend = TrinoGovernanceBackend(trino=trino)

    backend.list_policies(table_name="marts.orders")

    assert trino.queries == ['SHOW GRANTS ON TABLE "marts"."orders"']


def test_apply_policy_preserves_qualified_table_names() -> None:
    trino = _FakeTrino()
    backend = TrinoGovernanceBackend(trino=trino)

    backend.apply_policy(
        policy=AccessPolicy(
            table_pattern="marts.orders",
            principal="analyst_role",
            action="SELECT",
            effect="GRANT",
        )
    )

    assert trino.queries == ['GRANT SELECT ON TABLE "marts"."orders" TO "analyst_role"']


def test_revoke_policy_preserves_qualified_table_names() -> None:
    trino = _FakeTrino()
    backend = TrinoGovernanceBackend(trino=trino)

    backend.revoke_policy(policy_id="SELECT:marts.orders:analyst_role")

    assert trino.queries == ['REVOKE SELECT ON TABLE "marts"."orders" FROM "analyst_role"']


@pytest.mark.parametrize("effect", ["GRANT", "DENY"])
def test_a_policy_for_some_columns_is_refused_and_not_widened(effect: str) -> None:
    trino = _FakeTrino()
    policy = AccessPolicy(
        table_pattern="marts.orders",
        principal="analyst_role",
        action="SELECT",
        effect=effect,
        columns=["order_id"],
    )
    with pytest.raises(ValueError, match="order_id.*column_masks"):
        TrinoGovernanceBackend(trino=trino).apply_policy(policy=policy)
    assert trino.queries == []


@pytest.mark.parametrize(
    ("connector", "refuses"), [("iceberg", True), ("delta_lake", True), ("hive", False)]
)
def test_says_when_the_tables_of_the_catalogue_take_no_grants(connector, refuses) -> None:
    class Trino:
        catalog = "warehouse"

        def execute(self, _query: str, params: tuple) -> list[tuple]:
            assert params == ("warehouse",)
            return [(connector,)]

    said = TrinoGovernanceBackend(trino=Trino()).takes_no_rules()
    assert bool(said) is refuses
    assert not refuses or "no grants for warehouse tables" in said
