"""The diagrams in the docs are generated, fit their shapes and stay current."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

canvas = importlib.import_module("docs_diagrams.canvas")
command = importlib.import_module("docs_diagrams.__main__")
drawings = importlib.import_module("docs_diagrams.drawings")

SVG = "{http://www.w3.org/2000/svg}"


def test_committed_diagrams_are_current() -> None:
    assert command.main(["--check"]) == 0


@pytest.mark.parametrize("name", sorted(drawings.DRAWINGS))
def test_every_diagram_is_a_titled_picture_used_by_a_page(name: str) -> None:
    picture = ElementTree.fromstring(drawings.DRAWINGS[name]().render())

    title = picture.find(f"{SVG}title")
    assert title is not None and title.text
    assert picture.get("viewBox", "").startswith(f"0 0 {canvas.WIDTH} ")
    pages = command.IMAGES.parent.rglob("*.md")
    assert any(f"images/{name}.svg" in page.read_text(encoding="utf-8") for page in pages)


def test_check_names_changed_missing_and_unknown_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(command, "IMAGES", tmp_path / "images")
    assert command.main([]) == 0
    assert command.main(["--check"]) == 0

    (tmp_path / "images" / "lineage.svg").write_text("edited by hand", encoding="utf-8")
    (tmp_path / "images" / "star-schema.svg").unlink()
    (tmp_path / "images" / "left-over.svg").write_text("", encoding="utf-8")

    assert command.main(["--check"]) == 1
    assert "left-over.svg, lineage.svg, star-schema.svg" in capsys.readouterr().err


def test_text_that_does_not_fit_is_refused() -> None:
    diagram = canvas.Diagram("Example")

    with pytest.raises(ValueError, match="needs .* units, has 50"):
        diagram.box(20, 20, 60, 40, "far too long for this box")
    with pytest.raises(ValueError, match="needs .* units, has 32"):
        diagram.table(20, 20, [("id", 40)], [["a long value"]])
    with pytest.raises(ValueError, match="Example"):
        diagram.text(400, 20, "runs off the card")


def test_shapes_outside_the_card_are_refused() -> None:
    with pytest.raises(ValueError, match="outside 0..440"):
        canvas.Diagram("Example").rect(400, 20, 60, 40)


def test_labels_are_escaped() -> None:
    diagram = canvas.Diagram("a < b")
    diagram.text(20, 20, "x > 1 & y")

    assert "x &gt; 1 &amp; y" in diagram.render()
