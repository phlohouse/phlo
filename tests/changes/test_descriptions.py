"""What people say about tables, in the project's files."""

from pathlib import Path

import pytest

from phlo.changes import words
from phlo.changes.records import Change, ChangedFile
from phlo.description_files import WordsFor
from phlo.descriptions import described, plan_words, read_descriptions
from phlo.exceptions import PhloConfigError


def _save(root: Path, said: WordsFor) -> str:
    (file,) = plan_words(root, [said])
    path = root / file.path
    path.parent.mkdir(exist_ok=True)
    path.write_text(file.content)
    return file.content


def test_words_are_written_read_and_taken_away(tmp_path: Path) -> None:
    table = {"table": "gold.sales", "asset": "sales"}
    text = _save(tmp_path, WordsFor(**table, columns={"City": "Where.", "id": ""}))
    assert text == "table: gold.sales\ncolumns:\n  City: Where.\n"

    path = tmp_path / "descriptions/gold.sales.yml"
    path.write_text(f"# Ours.\n{text}")
    said = WordsFor(**table, description="Sales.", columns={"city": "Which city.", "id": "Its id."})
    assert _save(tmp_path, said) == (
        "# Ours.\ntable: gold.sales\ndescription: Sales.\ncolumns:\n"
        "  City: Which city.\n  id: Its id.\n"
    )
    found = described(tmp_path, None, "GOLD.SALES")
    assert found is not None
    assert (found.description, dict(found.columns)) == (
        "Sales.",
        {"city": "Which city.", "id": "Its id."},
    )
    _save(tmp_path, WordsFor(**table, description="", columns={"id": ""}))
    found = described(tmp_path, "gold.sales")
    assert found is not None
    assert (found.description, dict(found.columns)) == (None, {"city": "Which city."})


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("table: gold.sales\ncolumn: {}\n", "column: Extra inputs"),
        ("table: [\n", "could not be read"),
        ("table: gold.a\n", "described in two files"),
    ],
)
def test_a_wrong_file_is_named(tmp_path: Path, text: str, why: str) -> None:
    folder = tmp_path / "descriptions"
    folder.mkdir()
    (folder / "a.yml").write_text("table: gold.a\ndescription: A.\n")
    (folder / "b.yml").write_text(text)
    with pytest.raises(PhloConfigError) as refused:
        read_descriptions(tmp_path)
    assert why in " ".join([refused.value.message, *refused.value.suggestions])
    assert "b.yml" in " ".join([refused.value.message, *refused.value.suggestions])
    # A page still shows the others.
    assert described(tmp_path, "gold.a") is not None


def _change(path: str, before: str | None, content: str) -> Change:
    file = ChangedFile(path=path, before=before, content=content)
    return Change.model_validate(
        {
            "id": "sales-1",
            "model": "sales",
            "by": "ada",
            "created_at": "2026-12-25T00:00:00Z",
            "updated_at": "2026-12-25T00:00:00Z",
            "files": [file],
        }
    )


@pytest.mark.parametrize(
    ("path", "before", "content", "builds"),
    [
        ("descriptions/a.yml", None, "table: a\n", False),
        ("semantic/a.yml", None, "metrics: []\n", False),
        ("models/a.sql", "select 1", "select 2", True),
        (
            "models/a.yml",
            "models: [{name: a, description: x}]",
            "models: [{name: a, description: y, columns: [{name: id, description: z}]}]",
            False,
        ),
        (
            "models/a.yml",
            "models: [{name: a}]",
            "models: [{name: a, columns: [{name: id, tests: [unique]}]}]",
            True,
        ),
        ("models/a.yml", None, "version: 2\nmodels: [{name: a, description: y}]", False),
        ("models/a.yml", "[", "models: []", True),
    ],
)
def test_only_words_build_nothing(
    path: str, before: str | None, content: str, builds: bool
) -> None:
    assert words.builds(_change(path, before, content)) is builds


def test_words_that_cannot_be_read_do_not_go_live(tmp_path: Path) -> None:
    with pytest.raises(PhloConfigError):
        words.check(tmp_path, _change("descriptions/a.yml", None, "tables: a\n"))
    with pytest.raises(PhloConfigError, match="cannot go live"):
        words.check(
            tmp_path,
            _change("semantic/a.yml", None, "metrics: [{name: a, type: simple, measure: b}]\n"),
        )
    # It loads, and every page that lists the metrics would still break on it.
    model = "{name: m, table: s.m, measures: [{name: b, agg: count}]}"
    metric = "{name: a, type: simple, measure: b, filter: 'gone = 1'}"
    with pytest.raises(PhloConfigError, match="metric 'a': unknown dimension 'gone'"):
        words.check(
            tmp_path,
            _change("semantic/a.yml", None, f"semantic_models: [{model}]\nmetrics: [{metric}]\n"),
        )
