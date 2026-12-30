"""Which of Observatory's pages a project has, with made-up packages that fill them."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from phlo.capabilities import (
    QueryEngineSpec,
    ReadOnlyQuerySpec,
    ReportRendererSpec,
    get_capability_registry,
    model_promotion,
)
from phlo.changes import model_files, records

from phlo_api import capability_pages as pages

Installed = Callable[..., None]


class Provider:
    """An installed package that keeps models in ``folders``."""

    def __init__(self, name: str, *folders: str, label: str | None = None) -> None:
        self.name, self.folders, self.label = name, folders, label

    def load(self) -> Callable[[], Provider]:
        return lambda: self

    def get_model_folders(self, project: Path) -> list[Path]:
        return [project / folder for folder in self.folders]

    def get_model_promotion(self) -> Any:
        return SimpleNamespace(label=self.label) if self.label else None


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[SimpleNamespace]:
    """An empty project in which nothing is installed that could fill a page."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    for name in ("PHLO_NOTEBOOK_KERNELS", "PHLO_TRANSFORMATION_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(pages, "discover_capabilities", lambda: None)
    monkeypatch.setattr(pages, "_of_branches", lambda _promotes: iter(()))
    registry = get_capability_registry()
    families = ("query_engine", "read_only_query", "report_renderer")
    before = {family: registry.list(family) for family in families}
    for family in families:
        registry.clear(family)

    def transformers(*providers: Provider) -> None:
        for module in (model_files, model_promotion):
            monkeypatch.setattr(module, "entry_points", lambda group: list(providers))

    transformers()
    yield SimpleNamespace(root=tmp_path, registry=registry, transformers=transformers)
    for family, specs in before.items():
        registry.clear(family)
        for spec in specs:
            registry.register(family, spec)


def _shown() -> dict[str, tuple[str | None, list[str]]]:
    return {page.page: (page.provider, page.actions) for page in pages.capability_pages()}


def _engine(project: SimpleNamespace, name: str, title: str | None) -> None:
    project.registry.register("query_engine", QueryEngineSpec(name=name, provider=object()))
    if title:
        project.registry.register(
            "read_only_query",
            ReadOnlyQuerySpec(name=name, provider=SimpleNamespace(display_name=title)),
        )


def test_a_project_with_nothing_installed_has_none_of_them(project: SimpleNamespace) -> None:
    assert _shown() == {}


def test_an_engine_that_people_can_read_with_brings_query(project: SimpleNamespace) -> None:
    _engine(project, "abacus", "Abacus")
    assert _shown() == {"query": ("Abacus", [])}


def test_an_engine_that_people_cannot_read_with_brings_nothing(project: SimpleNamespace) -> None:
    _engine(project, "abacus", None)
    assert _shown() == {}


def test_another_engine_than_the_projects_own_does_not_count(
    project: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    _engine(project, "abacus", None)
    _engine(project, "slide_rule", "Slide Rule")
    monkeypatch.setenv("PHLO_DEFAULT_CAPABILITIES", '{"query_engine": "abacus"}')
    assert _shown() == {}


def test_kernels_bring_notebooks(project: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHLO_NOTEBOOK_KERNELS", "1")
    assert _shown() == {"notebooks": (None, [])}


def test_whatever_draws_reports_brings_their_page(project: SimpleNamespace) -> None:
    project.registry.register("report_renderer", ReportRendererSpec("crayon", provider=object()))
    assert _shown() == {"reports": (None, [])}


def test_a_transformer_brings_its_models_and_changes(project: SimpleNamespace) -> None:
    project.transformers(Provider("loom", "weaves", label="Loom"))
    assert _shown() == {"models": ("Loom", ["create"]), "changes": ("Loom", [])}


def test_one_that_makes_no_model_of_a_query_does_not_offer_it(project: SimpleNamespace) -> None:
    project.transformers(Provider("loom", "weaves"))
    assert _shown()["models"] == ("loom", [])


def test_only_the_transformer_of_the_project_makes_models(
    project: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.transformers(Provider("loom", "weaves"), Provider("spindle", "yarns", label="Spindle"))
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "loom")
    assert _shown()["models"] == ("loom", [])


def test_one_whose_models_are_not_in_the_project_brings_no_page(project: SimpleNamespace) -> None:
    project.transformers(Provider("loom"), Provider("far", "../elsewhere", label="Far"))
    assert _shown() == {}


def test_of_two_transformers_the_page_names_the_projects_choice(
    project: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.transformers(
        Provider("loom", "weaves", label="Loom"), Provider("dye", "dyes", label="Dye")
    )
    assert _shown()["models"][0] == "Dye and Loom"
    monkeypatch.setenv("PHLO_TRANSFORMATION_PROVIDER", "loom")
    assert _shown()["models"][0] == "Loom"


def test_a_change_to_words_has_a_page_without_any_transformer(project: SimpleNamespace) -> None:
    folder = project.root / records.WRITTEN
    folder.mkdir(parents=True)
    (folder / "1-orders.json").write_text("{}")
    assert _shown() == {"changes": (None, [])}
    assert pages.has_capability_page("changes") and not pages.has_capability_page("models")
