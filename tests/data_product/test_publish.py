"""A whole data product is published in one step, or not at all."""

from __future__ import annotations

from pathlib import Path

import pytest

from phlo.data_product.evidence import EvidenceRecord
from phlo.data_product.models import TransitionOutcome, TransitionRequest, candidate_product_id
from phlo.data_product_projection import (
    CompositeEvidenceSource,
    DataProductAuthority,
    GovernanceSurfaceEvidenceSource,
    build_data_product_authority,
)
from phlo.data_product_publish import (
    GROUPS,
    Publishing,
    groups,
    groups_namespace,
    groups_namespace_by_folder,
    look,
    publish,
)
from phlo.data_product_state import new_memory_store
from phlo.governance.surface import GovernanceSurface, GovernedTable
from phlo.plugins.observatory_settings import (
    InMemorySettingsService,
    SettingsScope,
    StorageCorruptionError,
)

pytestmark = pytest.mark.core_regression

TABLES = ("raw.orders", "gold.sales")


class Checks:
    """Quality checks whose result a test can change."""

    def __init__(self) -> None:
        self.failed: set[str] = set()

    def evidence(self, subject, kinds):
        if "quality_checks" not in kinds:
            return ()
        passed = {"passed": subject not in self.failed}
        return (EvidenceRecord("quality_checks", subject, payload=passed, source="test"),)


@pytest.fixture
def checks() -> Checks:
    return Checks()


def _authority(tmp_path: Path, checks: Checks, review: str = "optional") -> DataProductAuthority:
    (tmp_path / "phlo.yaml").write_text(f"name: shop\nchanges:\n  review: {review}\n")
    surface = GovernanceSurface(
        {
            table: GovernedTable(
                table=table, published=True, owner="Sales", classifications=("internal",)
            )
            for table in TABLES
        }
    )
    return build_data_product_authority(
        str(tmp_path),
        store=new_memory_store(),
        surface=surface,
        evidence_source=CompositeEvidenceSource(GovernanceSurfaceEvidenceSource(surface), checks),
    )


def _publish(
    authority: DataProductAuthority, actor: str = "ann@x.org", action: str = "one"
) -> Publishing:
    return publish(authority, TABLES, actor=actor, owner="Sales", action_id=action)


def test_every_table_is_published_at_once(tmp_path: Path, checks: Checks) -> None:
    authority = _authority(tmp_path, checks)

    before = look(authority, TABLES, "ann@x.org")
    done = _publish(authority)

    assert before.state == "ready"
    assert [table.state for table in done.tables] == ["published", "published"]
    assert "The checks of its last run passed." in done.tables[0].has
    assert authority.record("raw.orders").owner == "Sales"
    assert _publish(authority, action="two").state == "published"


def test_nothing_is_published_when_one_table_lacks_something(
    tmp_path: Path, checks: Checks
) -> None:
    checks.failed.add("gold.sales")
    authority = _authority(tmp_path, checks)

    done = _publish(authority)

    assert done.state == "blocked"
    assert [table.state for table in done.tables] == ["ready", "blocked"]
    assert done.tables[1].lacks == ("Every check that can stop a load has to pass first.",)
    assert authority.record(candidate_product_id("raw.orders")) is None


def test_it_goes_on_where_it_stopped(tmp_path: Path, checks: Checks) -> None:
    authority = _authority(tmp_path, checks)
    publish(authority, TABLES[:1], actor="ann@x.org", owner=None, action_id="one")

    assert [table.state for table in look(authority, TABLES, None).tables] == [
        "published",
        "ready",
    ]
    assert _publish(authority, action="two").state == "published"


def test_it_says_when_only_a_part_was_published(
    tmp_path: Path, checks: Checks, monkeypatch: pytest.MonkeyPatch
) -> None:
    authority = _authority(tmp_path, checks)
    transition = authority.transition

    def fails_meanwhile(request: TransitionRequest) -> TransitionOutcome:
        if request.action == "publish":
            checks.failed.add(TABLES[1])
        return transition(request)

    monkeypatch.setattr(authority, "transition", fails_meanwhile)
    done = _publish(authority)

    assert [table.state for table in done.tables] == ["published", "blocked"]
    assert done.published_now == (TABLES[0],)


def test_a_required_review_takes_somebody_else(tmp_path: Path, checks: Checks) -> None:
    authority = _authority(tmp_path, checks, review="required")

    first = look(authority, TABLES, "ann@x.org")
    asked = _publish(authority)
    again = _publish(authority, action="two")
    ahead = look(authority, TABLES, "bob@x.org")
    approved = _publish(authority, actor="bob@x.org", action="three")

    assert first.review_required and asked.review_required
    # Whoever approves it waits for nobody.
    assert not ahead.review_required
    assert asked.state == again.state == "review"
    assert asked.tables[0].lacks == ("Someone else has to approve it, because you asked for it.",)
    assert authority.record(candidate_product_id("raw.orders")).asked_by == "ann@x.org"
    assert ahead.state == "ready"
    assert approved.state == "published"


def test_somebody_without_a_name_cannot_approve_what_a_known_person_asked(
    tmp_path: Path, checks: Checks
) -> None:
    authority = _authority(tmp_path, checks, review="required")
    _publish(authority)

    assert _publish(authority, actor="anonymous", action="two").state == "review"


def test_without_sign_in_there_is_nobody_to_wait_for(tmp_path: Path, checks: Checks) -> None:
    authority = _authority(tmp_path, checks, review="required")

    assert not look(authority, TABLES, "dev@localhost").review_required
    assert _publish(authority, actor="dev@localhost").state == "published"


def test_one_step_at_a_time_takes_somebody_else_too(tmp_path: Path, checks: Checks) -> None:
    authority = _authority(tmp_path, checks, review="required")
    _publish(authority)

    outcome = authority.transition(
        TransitionRequest(
            resource_id="candidate:raw.orders", action="promote", action_id="x", actor="ann@x.org"
        )
    )

    assert outcome.status.value == "blocked"
    assert "Someone else has to approve it" in outcome.message


def test_a_table_that_was_taken_out_of_use_stops_the_whole(tmp_path: Path, checks: Checks) -> None:
    authority = _authority(tmp_path, checks)
    _publish(authority)
    authority.transition(
        TransitionRequest(resource_id="raw.orders", action="retire", action_id="r", actor="ann")
    )

    done = _publish(authority, action="two")

    assert done.state == "blocked"
    assert done.tables[0].lacks == ("It was taken out of use, which is final.",)


def test_a_check_that_fails_meanwhile_is_named(tmp_path: Path, checks: Checks, monkeypatch) -> None:
    authority = _authority(tmp_path, checks)
    move = authority.transition

    def fails_later(request):
        if request.action == "promote":
            checks.failed.add("raw.orders")
        return move(request)

    monkeypatch.setattr(authority, "transition", fails_later)

    done = _publish(authority)

    assert done.tables[0].state == "blocked"
    assert done.tables[0].lacks == ("Every check that can stop a load has to pass first.",)
    assert authority.record(candidate_product_id("gold.sales")) is None


def _kept(name: str = "Shop sales", status: str = "draft") -> dict:
    return {
        "product_id": "shop",
        "env": "sandbox",
        "name": name,
        "owner": "Sales",
        "status": status,
        "member_table_ids": ["raw.orders"],
    }


def test_commands_find_the_data_products_by_the_projects_name(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    store = InMemorySettingsService()
    assert groups(store, tmp_path) == []

    items = {"schema_version": 1, "items": [_kept("By folder"), _kept(status="archived")]}
    store.put(SettingsScope.GLOBAL, groups_namespace_by_folder(tmp_path), items)
    assert [group.name for group in groups(store, tmp_path)] == ["By folder"]

    named = groups_namespace(tmp_path)
    assert named and GROUPS in named
    store.put(SettingsScope.GLOBAL, named, {"schema_version": 1, "items": [_kept()]})
    assert groups(store, tmp_path)[0].tables == ("raw.orders",)

    store.put(SettingsScope.GLOBAL, named, {"schema_version": 1, "items": [{"env": "x"}]})
    with pytest.raises(StorageCorruptionError):
        groups(store, tmp_path)
