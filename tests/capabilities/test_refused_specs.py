"""Specs and evidence that phlo refuses to hold, one wrong field at a time."""

from __future__ import annotations

from datetime import UTC, datetime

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
