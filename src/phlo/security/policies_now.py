"""The project's ``access_policies`` as its files have them now.

A server keeps the rest of the project's settings for as long as it runs. These
decide what is hidden from people, so a change counts from the next read. So does a
change of the models that a label is followed through.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from phlo.config.env import resolve_project_root
from phlo.config.project import as_current_format
from phlo.config.project_file import project_file_stamps, read_project_document
from phlo.security.access_policy import AccessPolicies
from phlo.security.labelled import Written, followed_labels
from phlo.security.labels import Followed
from phlo.security.reader import current_reader


def project_policies(root: Path | None = None) -> AccessPolicies | None:
    """Everything the project hides, from whomever. Raises ``ValueError`` while it is invalid."""
    where = resolve_project_root(root)
    return _read(where, project_file_stamps(where)).now(where)


def project_labels(root: Path | None = None) -> Followed:
    """Every column of the project with a label. Raises ``ValueError`` while that is invalid."""
    where = resolve_project_root(root)
    return followed_labels(_read(where, project_file_stamps(where)).labels, where)


def policies_for_reader(root: Path | None = None) -> AccessPolicies | None:
    """What is hidden from whoever reads now, or ``None`` when that is nothing."""
    policies = project_policies(root)
    return policies.for_reader(current_reader()) if policies is not None else None


def settings_now(root: Path | None = None) -> dict[str, Any]:
    """The project's settings as its files have them now, and none without a phlo.yaml."""
    try:
        return as_current_format(read_project_document(resolve_project_root(root)))
    except FileNotFoundError:
        return {}


@lru_cache(maxsize=4)
def _read(root: Path, _stamps: Any) -> Written:
    return Written(settings_now(root))
