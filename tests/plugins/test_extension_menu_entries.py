"""Every entry that a package adds to Observatory's menu leads to a page that exists."""

from __future__ import annotations

import tomllib
from importlib import import_module
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OWN_PAGES = ROOT / "packages/phlo-observatory/src/phlo_observatory/src/routes/_app"


def _extensions() -> dict[str, str]:
    """Each package's Observatory extension, as its project file declares it."""
    return {
        f"{file.parent.name}: {name}": target
        for file in sorted(ROOT.glob("packages/*/pyproject.toml"))
        for name, target in tomllib.loads(file.read_text(encoding="utf-8"))["project"]
        .get("entry-points", {})
        .get("phlo.plugins.observatory", {})
        .items()
    }


def _own_pages() -> set[str]:
    """The addresses of Observatory's own pages that need nothing filled in."""
    names = [
        file.relative_to(OWN_PAGES).with_suffix("").as_posix().replace(".", "/")
        for file in OWN_PAGES.rglob("*.tsx")
    ]
    return {f"/{name.removesuffix('index').strip('/')}" for name in names if "$" not in name}


@pytest.mark.parametrize("target", _extensions().values(), ids=_extensions().keys())
def test_a_menu_entry_leads_to_a_page(target: str) -> None:
    module, name = target.split(":")
    ui = getattr(import_module(module), name)().manifest.ui
    pages = _own_pages() | {route.path for route in ui.routes}
    assert {"/", "/assets", "/logs"} <= pages
    assert [entry.to for entry in ui.nav if entry.to not in pages] == []
