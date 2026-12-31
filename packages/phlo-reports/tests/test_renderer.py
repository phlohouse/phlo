"""QueryMD as phlo's report renderer."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from phlo.capabilities.report_renderers import QueryAnswer, ReportInvalid, ReportRenderer

from phlo_reports.image_build import uses_reports
from phlo_reports.plugin import ReportsProvider
from phlo_reports.renderer import QueryMDRenderer

REPORT = """```report
title: Sales
parameters: {city: Leeds}
queries:
  days: |
    SELECT sold_on, revenue FROM marts.daily_sales WHERE city = $city
charts:
  daily: {query: days, type: line, x: sold_on, y: revenue}
```

# Sales in {{ param:city }}

{{ chart:daily }}

{{ table:days }}
"""
RENDERER = QueryMDRenderer()


def draw(root, text=REPORT, values=None, answer=None):
    asked = []

    def run(name, sql, parameters):
        asked.append((name, sql.strip(), dict(parameters)))
        return answer or QueryAnswer(
            ["sold_on", "revenue"],
            [[date(2026, 1, 1), 5.5], [date(2026, 1, 2), 7.0]],
            frozenset({"city"}),
        )

    page = RENDERER.render(
        root / "sales.md",
        text,
        root=root,
        values=values or {},
        run=run,
        sources=lambda: {"marts.daily_sales": {"type": "table"}},
    )
    return page, asked


def test_the_package_offers_the_renderer():
    (spec,) = ReportsProvider().get_report_renderers()

    assert spec.name == "querymd" and isinstance(spec.provider, ReportRenderer)
    assert ReportsProvider().get_resources() == []


def test_the_example_in_the_guide_is_a_report(tmp_path):
    example = RENDERER.guide.split("````markdown\n")[1].split("````")[0]

    def run(name, sql, parameters):
        if name == "total":
            return QueryAnswer(["revenue", "cities"], [[1234.5, 2]], frozenset({"since"}))
        return QueryAnswer(
            ["sold_on", "city", "revenue"],
            [[date(2026, 1, 1), "Leeds", 5.5], [date(2026, 1, 2), "Bath", 7.0]],
            frozenset({"since"}),
        )

    page = RENDERER.render(
        tmp_path / "a.md", example, root=tmp_path, values={}, run=run, sources=dict
    )
    assert "2 cities brought in 1,234" in page.html and page.warnings == ()


def test_an_outline_has_what_phlo_needs_to_run_it(tmp_path):
    outline = RENDERER.outline(tmp_path / "sales.md", REPORT, root=tmp_path)

    assert outline.title == "Sales" and outline.parameters == {"city": "Leeds"}
    assert "FROM marts.daily_sales" in outline.queries["days"]


def test_a_page_is_drawn_from_the_rows_phlo_hands_over(tmp_path):
    page, asked = draw(tmp_path, values={"city": "Bath"})

    assert [(name, values) for name, _, values in asked] == [("days", {"city": "Bath"})]
    assert "Sales in Bath" in page.html and "7" in page.html
    assert page.warnings == ()


def test_what_a_report_defines_and_never_shows_is_a_warning(tmp_path):
    page, _ = draw(
        tmp_path, REPORT.replace("{{ table:days }}", "").replace("{{ chart:daily }}", "")
    )

    assert page.warnings and "daily" in " ".join(page.warnings)


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("# No block", "```report"),
        ("```report\ntitle: [\n```\n", "while parsing"),
        ("```report\nchart: {}\n```\n", "chart"),
        (REPORT.replace("query: days", "query: weeks"), "weeks"),
        (
            REPORT.replace("title:", "sources: {a: {type: csv, path: a.csv}}\ntitle:"),
            "Remove sources",
        ),
        (REPORT.replace("title:", "include: [../../secret.yml]\ntitle:"), "secret.yml"),
    ],
)
def test_a_mistake_in_a_report_says_what_to_change(tmp_path, text, said):
    with pytest.raises(ReportInvalid) as refused:
        RENDERER.outline(tmp_path / "sales.md", text, root=tmp_path)
        draw(tmp_path, text)

    assert said in str(refused.value)


def test_a_query_that_cannot_run_is_a_mistake_in_the_report(tmp_path):
    def run(name, sql, parameters):
        raise ValueError("There is no table marts.daily_sales")

    with pytest.raises(ReportInvalid, match="no table"):
        RENDERER.render(
            tmp_path / "sales.md", REPORT, root=tmp_path, values={}, run=run, sources=dict
        )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT sold_on, revenue\nFROM marts.daily_sales;\n",
        "SELECT '```' AS fence, ': #' AS odd   \n\n\tFROM t -- 100% & <b>",
        "  WITH a AS (\n    SELECT 1\n  )\n  SELECT * FROM a",
    ],
)
def test_a_starter_reads_back_with_its_sql(tmp_path, sql):
    text = RENDERER.starter("Sales: 'March' #1", sql)
    outline = RENDERER.outline(tmp_path / "sales.md", text, root=tmp_path)

    assert outline.title == "Sales: 'March' #1"
    assert outline.queries["rows"].split() == sql.rstrip().rstrip(";").split()
    assert "Sales" in draw(tmp_path, text)[0].html


def test_without_a_browser_a_print_says_what_is_missing(monkeypatch):
    monkeypatch.setenv("QUERYMD_BROWSER", "/nowhere/chrome")

    with pytest.raises(ReportInvalid):
        RENDERER.pdf("<h1>Sales</h1>")


def test_the_browser_for_pdfs_goes_into_every_image_that_makes_them(tmp_path) -> None:
    from importlib.metadata import entry_points

    from phlo.plugins.compose.image_build import render_dockerfile

    (contributor,) = (
        found.load() for found in entry_points(group="phlo.image_builds") if found.name == "reports"
    )
    assert contributor(tmp_path) is None
    (tmp_path / "uv.lock").write_text('[[package]]\nname = "phlo-reports"\n', encoding="utf-8")
    packages = Path(__file__).resolve().parents[2]
    for image in ("phlo-api/src/phlo_api", "phlo-dagster/src/phlo_dagster"):
        dockerfile = (packages / image / "Dockerfile").read_text(encoding="utf-8")
        rendered = render_dockerfile(dockerfile, [contributor(tmp_path)])
        assert rendered.index("chromium") < rendered.rindex("\nUSER ")
        # Chromium's packages make a system group, which would take a fixed id that comes later.
        assert "--gid 9" not in rendered[rendered.index("chromium") :]


@pytest.mark.parametrize(
    ("file", "text", "uses"),
    [
        ("pyproject.toml", '[project]\ndependencies = ["phlo-reports>=0.1"]\n', True),
        ("pyproject.toml", '[project]\ndependencies = ["phlo[lake,reports]"]\n', True),
        ("pyproject.toml", '[project]\ndependencies = ["phlo[lake]", "reports"]\n', False),
        ("pyproject.toml", "[project\n", False),
        ("uv.lock", '[[package]]\nname = "phlo-reports"\n', True),
        ("uv.lock", '[[package]]\nname = "phlo"\n', False),
        (
            "uv.lock",
            '[[package]]\nname = "phlo"\n[package.metadata]\nrequires-dist = '
            """[{ name = "phlo-reports", marker = "extra == 'reports'" }]\n""",
            False,
        ),
    ],
)
def test_only_a_project_that_uses_reports_gets_the_browser(tmp_path, file, text, uses) -> None:
    (tmp_path / file).write_text(text, encoding="utf-8")
    assert uses_reports(tmp_path) is uses


def test_a_report_is_set_in_the_faces_of_observatory(tmp_path):
    page, _ = draw(tmp_path)

    assert '--body: "Geist"' in page.html and '--mono: "Geist Mono"' in page.html
    # The chart is drawn in it too, on the page and in its static picture.
    assert '"font":"Geist"' in page.html and 'font-family="Geist"' in page.html
    assert "Inter" not in page.html.partition("</style>")[0]
