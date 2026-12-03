"""Airbyte owns schema handling, so the DLT schema-change policy must fail loudly."""

import pytest

from phlo.exceptions import PhloConfigError
from phlo_airbyte.assets import phlo_airbyte_connection


def test_airbyte_refuses_the_policy_instead_of_ignoring_it():
    with pytest.raises(
        PhloConfigError, match="phlo-airbyte cannot enforce on_schema_change='freeze'"
    ):
        phlo_airbyte_connection("connection-id", ["t"], "raw", on_schema_change="freeze")


def test_airbyte_refuses_the_pii_policy_instead_of_ignoring_it():
    with pytest.raises(PhloConfigError, match="phlo-airbyte cannot apply the pii policy"):
        phlo_airbyte_connection("connection-id", ["t"], "raw", pii={"email": "hash"})
