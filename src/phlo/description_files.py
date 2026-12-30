"""What people want to say about a table, its owner, its domain and its age, and the files that say it.

These stand on their own because transformation providers and ``phlo.descriptions``
both use them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True)
class WordsFor:
    """New words for a table. An empty text takes the old one away."""

    # ``schema.table`` when it is one, and what phlo calls it.
    table: str
    asset: str
    # The file that makes it, relative to the project, when a model does.
    model_file: str | None = None
    description: str | None = None
    # A team or a person. Providers leave it out: it always goes in ``descriptions/``.
    owner: str | None = None
    # What it is about, such as Shop. As the owner.
    domain: str | None = None
    # After how many hours without a load it is late. 0 takes the limit away. As the owner.
    freshness_hours: int | None = None
    # Whether nothing may run it. False turns it on again. As the owner.
    turned_off: bool | None = None
    columns: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PlannedFile:
    """A file as it should read afterwards, relative to the project."""

    path: str
    content: str
