"""Airbyte declares that Phlo never sees its rows, so shared code refuses row policies."""

import pytest
from phlo.exceptions import PhloConfigError

from phlo_airbyte.assets import AIRBYTE_INGESTION_SUPPORT, phlo_airbyte_connection


def test_airbyte_declares_no_policy_application():
    assert AIRBYTE_INGESTION_SUPPORT.policy_application == "none"


@pytest.mark.parametrize(
    "policy",
    [{"on_schema_change": "freeze"}, {"pii": {"email": "hash"}}, {"change_tracking": True}],
)
def test_policy_refusal_is_generated_from_the_declaration(policy):
    name = next(iter(policy))
    with pytest.raises(PhloConfigError) as raised:
        phlo_airbyte_connection("connection-id", ["t"], "raw", **policy)
    message = str(raised.value)
    assert "airbyte declares ingestion policy application 'none'" in message
    assert name in message


def test_approve_is_refused_because_airbyte_writes_past_the_wap_candidate():
    with pytest.raises(PhloConfigError) as raised:
        phlo_airbyte_connection("connection-id", ["t"], "raw", approve=True)
    assert "so approve cannot be applied" in str(raised.value)
