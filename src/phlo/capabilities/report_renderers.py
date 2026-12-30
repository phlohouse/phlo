"""Report renderers: what turns a report file and its queries' rows into a page.

``reports/<name>.md`` holds a report's words, queries and charts. Core finds the
files, runs their SQL under the project's access rules and keeps what was built;
an installed ``report_renderer`` knows the format of the file and draws the page.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from pathlib import Path


class ReportInvalid(ValueError):
    """The report cannot be read or drawn as written. The message says what to change."""


@dataclass(frozen=True, slots=True)
class ReportOutline:
    """What a report says about itself, before any query runs."""

    title: str
    # By name, after everything that the file includes. Parameters stand in the SQL as $name.
    queries: Mapping[str, str]
    # The value of each parameter when nobody gives another.
    parameters: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class QueryAnswer:
    """The rows of one query, and which of the report's parameters its SQL uses."""

    columns: Sequence[str]
    rows: Sequence[Sequence[Any]]
    parameters: frozenset[str] = frozenset()


#: Runs one query by its name, its SQL and the report's parameters.
RunQuery = Callable[[str, str, Mapping[str, Any]], QueryAnswer]


@dataclass(frozen=True, slots=True)
class RenderedReport:
    """One page that holds everything it shows, and what its author should look at."""

    html: str
    warnings: tuple[str, ...] = field(default=())


@runtime_checkable
class ReportRenderer(Protocol):
    """Reads one report format and draws it."""

    @property
    def guide(self) -> str:
        """How to write a report, in Markdown: for people, and for what writes one for them."""
        ...

    def outline(self, path: Path, text: str, *, root: Path) -> ReportOutline:
        """Read ``text`` as the file ``path``. Files it names must be inside ``root``."""
        ...

    def render(
        self,
        path: Path,
        text: str,
        *,
        root: Path,
        values: Mapping[str, Any],
        run: RunQuery,
        sources: Callable[[], Mapping[str, Any]],
    ) -> RenderedReport:
        """Draw the report with ``values`` for its parameters.

        ``run`` answers its queries. ``sources`` says what they read, for the
        record that the page keeps, and is called after the last of them.
        """
        ...

    def pdf(self, html: str) -> bytes:
        """Print a page that ``render`` made. Raises ReportInvalid when it cannot here."""
        ...

    def starter(self, title: str, sql: str) -> str:
        """The text of a new report about the rows of ``sql``."""
        ...
