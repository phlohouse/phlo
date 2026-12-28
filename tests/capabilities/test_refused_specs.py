"""Specs and evidence that phlo refuses to hold, one wrong field at a time."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from phlo.capabilities.interfaces import ResourceRef
from phlo.capabilities.specs import IsolatedWriteSpec
from phlo.run_evidence import models
from phlo.run_evidence.reconciliation import RunObservation

MOMENT = datetime(2026, 1, 2, tzinfo=UTC)


@pytest.mark.parametrize("ref", ["", " ", " staging", "staging ", "main"])
def test_an_isolated_write_never_goes_to_the_live_tables(ref: str) -> None:
    with pytest.raises(ValueError, match="candidate ref and an exact actor"):
        IsolatedWriteSpec(ref, "loader")


@pytest.mark.parametrize("actor", ["", " ", " loader", "loader "])
def test_an_isolated_write_names_exactly_who_writes(actor: str) -> None:
    with pytest.raises(ValueError, match="candidate ref and an exact actor"):
        IsolatedWriteSpec("staging", actor)


@pytest.mark.parametrize(
    ("ref", "problem"),
    [
        (ResourceRef(" ", "a", "shop"), "non-empty resource_type and resource_id"),
        (ResourceRef("table", "", "shop"), "non-empty resource_type and resource_id"),
        (ResourceRef("table", "a", "other"), "tenant must match"),
        (ResourceRef("table", "a"), "tenant must match"),
    ],
)
def test_a_report_names_a_thing_of_its_own_project(ref: ResourceRef, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        models._validate_resource_ref(ref, "shop")
    models._validate_resource_ref(None, "shop")
    models._validate_resource_ref(ResourceRef("table", "a", "shop"), "shop")


@pytest.mark.parametrize("field", ["started_at", "finished_at", "heartbeat_at"])
def test_an_observation_says_its_time_zone(field: str) -> None:
    RunObservation("shop", "run", 1, status="running", **{field: MOMENT})
    with pytest.raises(ValueError, match="timezone-aware"):
        RunObservation("shop", "run", 1, status="running", **{field: MOMENT.replace(tzinfo=None)})


@pytest.mark.parametrize(
    ("project", "run", "attempt", "problem"),
    [
        (" ", "run", 1, "non-empty"),
        ("shop", "", 1, "non-empty"),
        ("shop", "run", 0, "positive"),
    ],
)
def test_an_observation_names_one_attempt_of_one_run(
    project: str, run: str, attempt: int, problem: str
) -> None:
    with pytest.raises(ValueError, match=problem):
        RunObservation(project, run, attempt, status="running")


KINDS = {
    models.PipelineRun: (),
    models.RunEvent: ("event", "started", "phlo", {}),
    models.RunStage: ("stage",),
    models.RunResource: ("resource",),
    models.RunLineageEdge: ("a", "b", "edge"),
    models.RunQualityResult: ("result", "check"),
    models.RunCatalogChange: ("change", "merge"),
    models.RunArtifact: ("artifact", "report"),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("attempt", [0, -1, True, "1", 1.0])
def test_every_piece_of_evidence_belongs_to_a_numbered_attempt(kind: Any, attempt: Any) -> None:
    kind("shop", "run", *KINDS[kind], attempt=2)
    with pytest.raises(ValueError, match="attempt must be a positive integer"):
        kind("shop", "run", *KINDS[kind], attempt=attempt)


@pytest.mark.parametrize(
    ("kind", "field"),
    [
        (kind, name)
        for kind in KINDS
        for name in kind.__dataclass_fields__
        if name.endswith("resource_ref")
    ],
)
def test_no_evidence_names_a_thing_of_another_project(kind: Any, field: str) -> None:
    kind("shop", "run", *KINDS[kind], **{field: ResourceRef("table", "a", "shop")})
    with pytest.raises(ValueError, match="tenant must match"):
        kind("shop", "run", *KINDS[kind], **{field: ResourceRef("table", "a", "other")})


@pytest.mark.parametrize("kind", [models.PipelineRun, models.RunStage])
def test_a_status_is_read_as_phlo_names_it(kind: Any) -> None:
    said = {"Succeeded ": "success", "failure": "failed", "canceled": "cancelled"}
    for status, name in said.items():
        assert kind("shop", "run", *KINDS[kind], status=status).status == name
    for status in ("odd", 3):
        with pytest.raises(ValueError):
            kind("shop", "run", *KINDS[kind], status=status)


@pytest.mark.parametrize(
    ("said", "outcome"),
    [
        (None, None),
        (" Promoted", "merged"),
        ("canceled", "cancelled"),
        ("conflict", "conflict"),
        ("rejected_quality", "skipped"),
        ("skipped_no_evidence", "skipped"),
        ("deleted", None),
    ],
)
def test_a_merge_outcome_is_read_for_what_it_was(said: str | None, outcome: str | None) -> None:
    assert models.canonical_merge_outcome(said) == outcome


@pytest.mark.parametrize("item", [{}, {"identity": 3}, 3])
def test_a_staged_object_says_which_it_is(item: Any) -> None:
    models.RunResource("shop", "run", "a", staged_objects=["b", {"identity": "c"}])
    with pytest.raises(ValueError, match="stable identity"):
        models.RunResource("shop", "run", "a", staged_objects=[item])
