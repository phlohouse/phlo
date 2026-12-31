"""Reports in QueryMD's format, drawn by QueryMD from rows that phlo hands it.

QueryMD opens no database here. phlo runs each query, so the project's access
rules hold, and ``sources`` in a report are refused.
"""

from __future__ import annotations

import tempfile
import warnings
from collections.abc import Callable, Mapping
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.report_renderers import (
    RenderedReport,
    ReportInvalid,
    ReportOutline,
    RunQuery,
)
from phlo.yaml_writer import yaml_line

if TYPE_CHECKING:
    from querymd import Answer, Fonts


def _fonts() -> Fonts:
    """The faces of Observatory, which shows the reports (Geist 1.10.0, npm package ``geist``)."""
    from querymd import Fonts, Typeface

    folder = Path(__file__).parent / "fonts"
    return Fonts(
        text=Typeface("Geist", folder / "Geist-Variable.woff2", folder / "Geist-Variable.ttf"),
        code=Typeface("Geist Mono", folder / "GeistMono-Variable.woff2"),
    )


class QueryMDRenderer:
    """Reads and draws QueryMD reports. QueryMD is imported once a project has a report."""

    @property
    def guide(self) -> str:
        """The format in short, with an example."""
        return (files("phlo_reports") / "guide.md").read_text(encoding="utf-8")

    def outline(self, path: Path, text: str, *, root: Path) -> ReportOutline:
        """The report's title, its queries and its parameters."""
        from querymd import resolve

        plan = _or_invalid(lambda: resolve(path, {}, text=text, root=root))
        if plan.config.get("sources"):
            raise ReportInvalid(
                "Remove sources: a report here reads the project's own tables, which its SQL "
                "names as schema.table"
            )
        return ReportOutline(
            title=str(plan.config.get("title") or path.stem),
            queries=dict(plan.queries),
            parameters=dict(plan.parameters),
        )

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
        """Draw the page, and gather what QueryMD warns about."""
        from querymd import compose

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            html = _or_invalid(
                lambda: compose(
                    path,
                    dict(values),
                    runner=_Runner(run, sources),
                    text=text,
                    root=root,
                    fonts=_fonts(),
                )
            )
        said = [
            str(item.message)
            for item in caught
            if (item.category.__module__ or "").startswith("querymd")
        ]
        return RenderedReport(html, tuple(dict.fromkeys(said)))

    def pdf(self, html: str) -> bytes:
        """Print the page with the Chrome, Chromium or Edge of this machine."""
        from querymd.render import write_pdf

        with tempfile.TemporaryDirectory(prefix="phlo-report-") as folder:
            page = Path(folder) / "report.html"
            page.write_text(html, encoding="utf-8")
            printed = _or_invalid(lambda: write_pdf(page, Path(folder) / "report.pdf"))
            return printed.read_bytes()

    def starter(self, title: str, sql: str) -> str:
        """A report with one query and a table of its rows."""
        # A block, so that the SQL reads as it was written.
        rows = "".join(f"    {line}".rstrip() + "\n" for line in _lines(sql))
        return (
            f"```report\ntitle: {yaml_line(title)}\nqueries:\n  rows: |\n{rows}```\n\n"
            f"# {title}\n\n{{{{ table:rows }}}}\n"
        )


class _Runner:
    """QueryMD's way to ask for rows, answered by phlo."""

    def __init__(self, run: RunQuery, sources: Callable[[], Mapping[str, Any]]) -> None:
        self._run = run
        self._sources = sources

    def run(self, name: str, sql: str, parameters: dict[str, Any]) -> Answer:
        from querymd import Answer

        answer = self._run(name, sql, parameters)
        return Answer(
            list(answer.columns), [tuple(row) for row in answer.rows], set(answer.parameters)
        )

    def sources(self) -> dict[str, Any]:
        return dict(self._sources())


def _lines(sql: str) -> list[str]:
    return sql.expandtabs(4).strip().rstrip(";").rstrip().splitlines()


def _or_invalid[Answered](work: Callable[[], Answered]) -> Answered:
    """Do ``work``, and say what is wrong with the report instead of how it failed."""
    import yaml

    try:
        return work()
    except (ValueError, yaml.YAMLError, OSError) as exc:
        raise ReportInvalid(str(exc)) from exc
