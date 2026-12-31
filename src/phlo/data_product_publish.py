"""Publish all tables of a data product in one step.

phlo keeps the state of each table by itself, so publishing three tables takes twelve
transitions. This takes them together: first it looks at every table and says what it has and
what it lacks, and only when none lacks anything does it move them. Each move is still one of
:class:`phlo.data_product_projection.DataProductAuthority`, with its own audit record.

Where the project asks for a second person (``changes.review: required``), the first one to
publish puts the tables up for review, and somebody else publishes them.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from phlo.config.project import get_project_name_from_config
from phlo.data_product.models import (
    PublicationState,
    ReviewState,
    TransitionRequest,
    TransitionStatus,
    candidate_product_id,
)
from phlo.data_product_projection import (
    CONTROL_CLASSIFICATION,
    CONTROL_DECLARATIONS,
    CONTROL_OWNER,
    CONTROL_QUALITY,
    DataProductAuthority,
)
from phlo.plugins.observatory_settings import SettingsScope, SettingsStore, StorageCorruptionError

PUBLISH_SCOPE = "lakehouse:operate"
GROUPS = "v1_data_products"

State = Literal["published", "ready", "review", "blocked"]

_HAS = {
    CONTROL_DECLARATIONS: "The code says what it promises and who may read it.",
    CONTROL_OWNER: "It has an owner.",
    CONTROL_CLASSIFICATION: "It says how sensitive its data is.",
    CONTROL_QUALITY: "The checks of its last run passed.",
}
_GONE = {
    PublicationState.RETIRED.value: "It was taken out of use, which is final.",
    ReviewState.REJECTED.value: "Its review turned it down, which is final.",
}


@dataclass(frozen=True, slots=True)
class TableToPublish:
    """One table on its way to being published."""

    # As the data product names it.
    table_id: str
    # ``review`` waits for somebody else to approve it. ``ready`` can be published now.
    state: State
    has: tuple[str, ...] = ()
    lacks: tuple[str, ...] = ()

    def to_read_model(self) -> dict[str, Any]:
        """Return the table as the API and the command line show it."""
        return {
            "table_id": self.table_id,
            "state": self.state,
            "has": list(self.has),
            "lacks": list(self.lacks),
        }


@dataclass(frozen=True, slots=True)
class Publishing:
    """What stands in the way of a data product, or what publishing it did."""

    tables: tuple[TableToPublish, ...]
    # Somebody else than this person has to approve it before it is published.
    review_required: bool = False
    # What this very step published, also where it stopped at a later table.
    published_now: tuple[str, ...] = ()

    @property
    def state(self) -> State:
        """The state of the whole: that of the table that is furthest behind."""
        states = {table.state for table in self.tables}
        order: tuple[State, ...] = ("blocked", "review", "ready", "published")
        return next((state for state in order if state in states), "blocked")

    def to_read_model(self) -> dict[str, Any]:
        """Return it as the API and the command line show it."""
        return {
            "state": self.state,
            "review_required": self.review_required,
            "tables": [table.to_read_model() for table in self.tables],
        }


def look(authority: DataProductAuthority, tables: Sequence[str], actor: str | None) -> Publishing:
    """Say of each table what it has, what it lacks and how far it is. Changes nothing."""
    found = tuple(_look(authority, table, actor) for table in tables)
    return Publishing(
        tables=found,
        review_required=authority.needs_someone_else(actor)
        and any(
            table.state == "review" or not _is_put_up(authority, table.table_id) for table in found
        ),
    )


def publish(
    authority: DataProductAuthority,
    tables: Sequence[str],
    *,
    actor: str | None,
    owner: str | None,
    action_id: str,
) -> Publishing:
    """Publish all of the tables, or none when one of them lacks something.

    A table that is published already stays as it is, so that asking again after a new table
    joined, or after something stopped halfway, does what is left.
    """
    before = look(authority, tables, actor)
    if before.state == "blocked":
        return before
    refused: dict[str, str] = {}
    moved: set[str] = set()
    for table in before.tables:
        # A data product may name one table twice: by itself and by the asset that writes it.
        which = authority.canonical_id(table.table_id)
        if table.state != "ready" or which in moved:
            continue
        moved.add(which)
        why = _move(authority, table.table_id, actor=actor, owner=owner, action_id=action_id)
        if why is not None:
            refused[table.table_id] = why
            # Somebody else is at it, or a check failed meanwhile. The rest waits for a new look.
            break
    after = look(authority, tables, actor)
    ready = {table.table_id for table in before.tables if table.state == "ready"}
    return Publishing(
        tables=tuple(
            TableToPublish(table.table_id, "blocked", table.has, (refused[table.table_id],))
            if table.table_id in refused
            else table
            for table in after.tables
        ),
        review_required=after.review_required,
        published_now=tuple(
            table.table_id
            for table in after.tables
            if table.state == "published" and table.table_id in ready
        ),
    )


def _is_put_up(authority: DataProductAuthority, table: str) -> bool:
    """Whether somebody put the table up for review, or it is past that."""
    reviewed = authority.record(candidate_product_id(table))
    return authority.record(table) is not None or (
        reviewed is not None and reviewed.current_state == ReviewState.REVIEW.value
    )


def _look(authority: DataProductAuthority, table: str, actor: str | None) -> TableToPublish:
    published = authority.record(table)
    candidate = candidate_product_id(table)
    if published is None:
        reviewed = authority.record(candidate)
        state = reviewed.current_state if reviewed else None
        # What a later step asks for counts now, or the table would stop halfway.
        verdicts = [
            authority.readiness(candidate, "promote"),
            authority.readiness(table, "publish"),
        ]
    else:
        state = published.current_state
        verdicts = [authority.readiness(table, "publish")]
    if state in _GONE:
        return TableToPublish(table, "blocked", lacks=(_GONE[state],))
    has = _once(
        _HAS.get(control["control"], f"{control['control'].replace('_', ' ').capitalize()}.")
        for verdict in verdicts
        for control in verdict.controls
        if control["control"] and control["status"] == "passed"
    )
    lacks = _once(reason for verdict in verdicts for reason in verdict.reasons)
    if state == PublicationState.PUBLISHED.value:
        return TableToPublish(table, "published", has, lacks)
    if not all(verdict.ready for verdict in verdicts):
        return TableToPublish(table, "blocked", has, lacks)
    if state == ReviewState.REVIEW.value and (why := authority.why_not_approve(candidate, actor)):
        return TableToPublish(table, "review", has, (why,))
    return TableToPublish(table, "ready", has)


def _once(words: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(words))


def _move(
    authority: DataProductAuthority,
    table: str,
    *,
    actor: str | None,
    owner: str | None,
    action_id: str,
) -> str | None:
    """Take the steps that a table still needs. Returns why it stopped, if it did."""
    # Whoever puts it up for review now does not also approve it.
    put_up = False
    steps = {
        None: "claim",
        ReviewState.CLAIMED.value: "review",
        ReviewState.REVIEW.value: "promote",
        PublicationState.DRAFT.value: "publish",
    }
    for _ in steps:
        published = authority.record(table)
        subject = table if published else candidate_product_id(table)
        record = published or authority.record(subject)
        state = record.current_state if record else None
        if state == PublicationState.PUBLISHED.value:
            return None
        step = steps.get(state)
        if step is None:
            return _GONE.get(str(state), f"It is {state} now. Look at it again.")
        if step == "promote" and put_up and authority.why_not_approve(subject, actor):
            return None
        outcome = authority.transition(
            TransitionRequest(
                resource_id=subject,
                action=step,
                action_id=f"{action_id}:{step}",
                actor=actor,
                scope=PUBLISH_SCOPE,
                expected_state=state or "open",
                owner=owner or actor,
            )
        )
        if outcome.status is TransitionStatus.BLOCKED:
            lacking = outcome.verdict is not None and not outcome.verdict.ready
            return " ".join(outcome.verdict.reasons) if lacking else outcome.message
        if outcome.status is TransitionStatus.CONFLICT:
            return "Somebody else changed it just now. Look at it again."
        put_up = put_up or step == "review"
    return None


@dataclass(frozen=True, slots=True)
class Group:
    """A named data product: tables that belong together, chosen in Observatory."""

    product_id: str
    env: str
    name: str
    owner: str
    tables: tuple[str, ...]


def groups_namespace(project_root: Path) -> str | None:
    """Where the project's named data products are kept, or None for one without a name.

    The project's name says which it is, because its folder has another path inside a
    container than for a command on the host.
    """
    name = get_project_name_from_config(project_root)
    return f"observatory.{GROUPS}.{sha256(name.encode()).hexdigest()}" if name else None


def groups_namespace_by_folder(project_root: Path) -> str:
    """Where they were kept before, and are for a project without a name."""
    return f"observatory.{GROUPS}.{sha256(str(project_root.resolve()).encode()).hexdigest()}"


def groups(store: SettingsStore, project_root: Path) -> list[Group]:
    """The named data products that are in use, of all environments."""
    named = groups_namespace(project_root)
    record = store.get(SettingsScope.GLOBAL, named) if named else None
    if record is None:
        record = store.get(SettingsScope.GLOBAL, groups_namespace_by_folder(project_root))
    if record is None:
        return []
    try:
        return [
            Group(
                product_id=item["product_id"],
                env=item["env"],
                name=item["name"],
                owner=item["owner"],
                tables=tuple(item["member_table_ids"]),
            )
            for item in record.settings["items"]
            if item["status"] == "draft"
        ]
    except (KeyError, TypeError) as exc:
        raise StorageCorruptionError("The project's data products cannot be read") from exc
