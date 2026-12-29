"""Identity and record invariants of the neutral data product core."""

from __future__ import annotations

import pytest

from phlo.data_product import (
    DATA_PRODUCT_STATE_SCHEMA_VERSION,
    CandidateRecord,
    DataProductRecord,
    PublicationState,
    ReviewState,
    candidate_product_id,
    data_product_table_id,
    is_candidate_product_id,
)


class TestIdentity:
    def test_candidate_ids_use_the_canonical_prefix(self) -> None:
        assert candidate_product_id("gold.customer_health") == "candidate:gold.customer_health"
        assert is_candidate_product_id("candidate:gold.customer_health")
        assert not is_candidate_product_id("gold.customer_health")

    def test_promotion_preserves_the_table_key(self) -> None:
        table_id = "gold.customer_health"
        assert data_product_table_id(candidate_product_id(table_id)) == table_id

    def test_invalid_ids_are_rejected(self) -> None:
        with pytest.raises(ValueError):
            candidate_product_id("")
        with pytest.raises(ValueError):
            candidate_product_id("gold:nested")
        with pytest.raises(ValueError):
            data_product_table_id("candidate:")


class TestStates:
    def test_terminal_states(self) -> None:
        from phlo.data_product import (
            FINAL_REVIEW_STATES,
            TERMINAL_PUBLICATION_STATES,
        )

        assert {ReviewState.REJECTED} == FINAL_REVIEW_STATES
        assert {PublicationState.RETIRED} == TERMINAL_PUBLICATION_STATES

    def test_state_enums_match_the_adr_vocabulary(self) -> None:
        assert {state.value for state in ReviewState} == {
            "claimed",
            "review",
            "promoted",
            "rejected",
        }
        assert {state.value for state in PublicationState} == {"draft", "published", "retired"}


class TestRecords:
    def test_records_carry_schema_version_two(self) -> None:
        candidate = CandidateRecord(
            product_id="candidate:gold.customer_health",
            table_id="gold.customer_health",
            state="claimed",
        )
        data_product = DataProductRecord(
            product_id="gold.customer_health",
            table_id="gold.customer_health",
            publication_state="draft",
        )
        assert candidate.schema_version == DATA_PRODUCT_STATE_SCHEMA_VERSION == 2
        assert data_product.schema_version == 2

    def test_candidate_record_identity_is_validated(self) -> None:
        with pytest.raises(ValueError):
            CandidateRecord(
                product_id="candidate:other_table",
                table_id="gold.customer_health",
                state="claimed",
            )
        with pytest.raises(ValueError):
            CandidateRecord(
                product_id="candidate:gold.customer_health",
                table_id="gold.customer_health",
                state="nonsense",
            )
        with pytest.raises(ValueError):
            CandidateRecord(
                product_id="candidate:gold.customer_health",
                table_id="gold.customer_health",
                state="claimed",
                promoted_product_id="gold.customer_health",
            )

    def test_data_product_record_rejects_candidate_ids(self) -> None:
        with pytest.raises(ValueError):
            DataProductRecord(
                product_id="candidate:gold.customer_health",
                table_id="gold.customer_health",
                publication_state="draft",
            )

    def test_read_models_round_trip_key_fields(self) -> None:
        data_product = DataProductRecord(
            product_id="gold.customer_health",
            table_id="gold.customer_health",
            publication_state="published",
            policy_version="v1",
        )
        model = data_product.to_read_model()
        assert model["product_id"] == "gold.customer_health"
        assert model["publication_state"] == "published"
        assert model["schema_version"] == 2
