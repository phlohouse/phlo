"""Sling cannot enforce the DLT schema-change policy, so setting it must fail loudly."""

import pytest

from phlo.exceptions import PhloConfigError
from phlo_sling.decorator import phlo_sling_replication


@pytest.mark.parametrize("value", ["evolve", "freeze", "discard_columns", "discard_rows"])
def test_sling_refuses_the_policy_instead_of_ignoring_it(value):
    with pytest.raises(
        PhloConfigError, match=f"phlo-sling cannot enforce on_schema_change='{value}'"
    ):
        phlo_sling_replication(
            stream_name="public.t",
            table_name="t",
            source_conn="PHLO_POSTGRES",
            group="raw",
            on_schema_change=value,
        )


def test_sling_refuses_the_pii_policy_instead_of_ignoring_it():
    with pytest.raises(PhloConfigError, match="phlo-sling cannot apply the pii policy"):
        phlo_sling_replication(
            stream_name="public.t",
            table_name="t",
            source_conn="PHLO_POSTGRES",
            group="raw",
            pii={"email": "hash"},
        )
