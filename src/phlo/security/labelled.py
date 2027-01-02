"""The project's ``access_policies`` with what its labels hide worked out for each table.

An engine knows nothing of labels. A rule about one becomes an ordinary rule for every
table that has such a column, so whatever enforces or shows rules does so for these too.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from phlo.config.env import resolve_project_root
from phlo.logging import get_logger
from phlo.model_columns import ProjectModels, project_models
from phlo.security.access_policy import (
    KEY,
    AccessPolicies,
    BecauseOfLabel,
    LabelAccessPolicy,
    TableAccessPolicy,
    read_access_policies,
)
from phlo.security.labels import Followed, Labels, follow, parse_labels
from phlo.security.labels_seen import Seen, labels_seen, note_labels

logger = get_logger(__name__)


def parse_access_policies(
    project_config: Mapping[str, Any], root: Path | None = None
) -> AccessPolicies | None:
    """The validated policies, ``None`` when the project has none.

    What labels hide depends on the models of the project in ``root``, or in the
    current one. Raises ``ValueError`` naming what is wrong.
    """
    policies = read_access_policies(project_config)
    labels = parse_labels(project_config)
    if policies is None or not policies.labels:
        return policies
    return with_labels(policies, followed_labels(labels, root))


def followed_labels(labels: Labels, root: Path | None = None) -> Followed:
    """Every column with a label, those of the project's models included."""
    if not labels:
        return Followed({})
    where = resolve_project_root(root)
    return follow(labels, models_of(where).models, labels_seen(where).tables)


def models_of(root: Path | None = None) -> ProjectModels:
    """The project's models. Raises ``ValueError`` when they cannot be listed.

    Without them nobody knows what else to hide, so nothing is read until then.
    """
    try:
        return project_models(resolve_project_root(root))
    except Exception as exc:
        raise ValueError(
            f"phlo cannot tell which columns are made from labelled ones: {exc}"
        ) from exc


def with_labels(policies: AccessPolicies, followed: Followed) -> AccessPolicies:
    """``policies`` with an entry for each table that a rule about a label hides some of."""
    tables = list(policies.tables)
    for table in sorted({*followed.tables, *followed.earlier}):
        # Labels that are hidden from the same people share an entry: an engine with
        # rules of its own cannot take many for one table.
        for who, labels in _by_audience(policies.labels):
            because = _hidden(followed, table, labels)
            if because:
                try:
                    tables.append(TableAccessPolicy.for_label(who, table, because))
                except ValueError as exc:
                    raise ValueError(
                        f"{KEY}: the label {labels[0]} cannot hide columns of {table}, "
                        f"because an engine needs plain names for that: {_first(exc)}"
                    ) from None
    found = policies.model_copy(update={"tables": tables})
    try:
        found.check_overlaps()
    except ValueError as exc:
        # The rules by themselves were fine, so it is the labels that make them too many.
        problem = str(exc).partition(":")[2].strip()
        raise ValueError(f"{KEY}: with the rules about labels, {problem}") from None
    return found


def _by_audience(rules: list[LabelAccessPolicy]) -> list[tuple[LabelAccessPolicy, list[str]]]:
    found: dict[str, tuple[LabelAccessPolicy, list[str]]] = {}
    for rule in rules:
        who = rule.model_dump_json(exclude={"label"})
        found.setdefault(who, (rule, []))[1].append(rule.label)
    return list(found.values())


def _hidden(followed: Followed, table: str, labels: list[str]) -> dict[str, BecauseOfLabel]:
    because: dict[str, BecauseOfLabel] = {}
    for column, found in followed.tables.get(table, {}).items():
        if label := next((one for one in labels if one in found), None):
            origin = found[label]
            because[column] = BecauseOfLabel(
                label, f"{origin.table}.{origin.column}" if origin else None
            )
    for column, left in followed.earlier.get(table, {}).items():
        if label := next((one for one in labels if one in left), None):
            because[column] = BecauseOfLabel(label, expected=False)
    return because


def _first(exc: ValueError) -> str:
    errors = getattr(exc, "errors", None)
    return errors()[0]["msg"].removeprefix("Value error, ") if callable(errors) else str(exc)


class Written:
    """The rules and labels as the files have them. Equal only to itself, to cache by."""

    def __init__(self, project_config: Mapping[str, Any]) -> None:
        self.policies = read_access_policies(project_config)
        self.labels = parse_labels(project_config)

    def now(self, root: Path) -> AccessPolicies | None:
        """The rules with what the labels hide of the models as they are now."""
        if self.policies is None or not self.policies.labels or not self.labels:
            return self.policies
        return _expanded(self, root, models_of(root), labels_seen(root))


@lru_cache(maxsize=4)
def _expanded(written: Written, root: Path, models: ProjectModels, seen: Seen) -> AccessPolicies:
    assert written.policies is not None
    followed = follow(written.labels, models.models, seen.tables)
    try:
        note_labels(root, followed)
    except OSError as exc:
        # A container can have the project read-only. Whoever saves or builds writes them down.
        logger.debug("labels_not_noted", error=str(exc))
    return with_labels(written.policies, followed)
