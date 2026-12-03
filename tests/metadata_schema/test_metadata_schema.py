"""Metadata schema components are well formed, discoverable and never edited."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from phlo.metadata_schema.core import RUN_EVIDENCE
from phlo.metadata_schema.ledger import (
    SchemaComponent,
    Step,
    discover_components,
)
from phlo.run_evidence import RUN_EVIDENCE_SCHEMA_VERSION

CHECKSUMS = Path(__file__).with_name("released_checksums.json")


def test_steps_must_be_numbered_from_one_in_order() -> None:
    with pytest.raises(ValueError, match="numbered 1..n"):
        SchemaComponent("x", (Step(2, "b", "SELECT 1"),))
    with pytest.raises(ValueError, match="numbered 1..n"):
        SchemaComponent("x", (Step(1, "a", "SELECT 1"), Step(3, "c", "SELECT 1")))


def test_offline_steps_need_a_ready_check() -> None:
    with pytest.raises(ValueError, match="ready check"):
        Step(1, "rewrite", "UPDATE t SET x = 1", offline=True)


def test_discovery_refuses_duplicates_and_foreign_objects() -> None:
    component = SchemaComponent("x", (Step(1, "a", "SELECT 1"),))
    with pytest.raises(ValueError, match="duplicate"):
        discover_components([component, (component,)])
    with pytest.raises(TypeError):
        discover_components([object()])
    assert discover_components([(component,)]) == (component,)


def test_installed_components_are_discovered() -> None:
    names = {component.name for component in discover_components()}
    assert {
        "phlo.run-evidence",
        "phlo.schema-registry",
        "phlo.compliance-audit",
        "phlo.service-token-nonces",
        "phlo-api",
        "phlo-lineage",
        "phlo-postgres.operation-controls",
        "phlo-postgres.settings",
        "phlo-postgres.ingestion-checkpoints",
    } <= names


def test_run_evidence_component_matches_the_store_version() -> None:
    assert RUN_EVIDENCE.head == RUN_EVIDENCE_SCHEMA_VERSION


def test_released_steps_are_never_edited() -> None:
    """A recorded checksum that no longer matches the shipped SQL stops a store.

    Add a new step instead of editing one, and add its checksum to
    released_checksums.json by hand once the step is final.
    """
    released = json.loads(CHECKSUMS.read_text(encoding="utf-8"))
    current = {
        f"{component.name}:{step.version}": step.checksum
        for component in discover_components()
        for step in component.steps
    }
    changed = sorted(key for key, checksum in released.items() if current.get(key) != checksum)
    assert not changed, f"released metadata schema steps were edited or removed: {changed}"
    unrecorded = sorted(set(current) - set(released))
    assert not unrecorded, (
        f"new metadata schema steps need an entry in {CHECKSUMS.name}: {unrecorded}"
    )
