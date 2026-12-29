"""What people say about tables, in the project's files."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from phlo.changes import words
from phlo.changes.records import Change, ChangedFile
from phlo.description_files import PlannedFile, WordsFor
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
        ("domains/shop/metrics/a.yml", None, "metrics: []\n", False),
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
            _change(
                "domains/shop/metrics/a.yml",
                None,
                "metrics: [{name: a, type: simple, measure: b}]\n",
            ),
        )
    # It loads, and every page that lists the metrics would still break on it.
    model = "{name: m, table: s.m, measures: [{name: b, agg: count}]}"
    metric = "{name: a, type: simple, measure: b, filter: 'gone = 1'}"
    with pytest.raises(PhloConfigError, match="metric 'a': unknown dimension 'gone'"):
        words.check(
            tmp_path,
            _change(
                "domains/shop/metrics/a.yml",
                None,
                f"semantic_models: [{model}]\nmetrics: [{metric}]\n",
            ),
        )


def test_an_owner_is_named_and_taken_off(tmp_path: Path) -> None:
    table = {"table": "gold.sales", "asset": "sales"}
    assert _save(tmp_path, WordsFor(**table, owner="finance")) == (
        "table: gold.sales\nowner: finance\n"
    )
    _save(tmp_path, WordsFor(**table, description="Sales."))
    found = described(tmp_path, "gold.sales")
    assert found is not None
    assert (found.owner, found.description) == ("finance", "Sales.")
    _save(tmp_path, WordsFor(**table, owner=""))
    found = described(tmp_path, "gold.sales")
    assert found is not None
    assert (found.owner, found.description) == (None, "Sales.")


def test_a_limit_is_set_and_taken_away(tmp_path: Path) -> None:
    table = {"table": "gold.sales", "asset": "sales"}
    assert _save(tmp_path, WordsFor(**table, freshness_hours=26)) == (
        "table: gold.sales\nfreshness_hours: 26\n"
    )
    _save(tmp_path, WordsFor(**table, owner="finance", freshness_hours=6))
    found = described(tmp_path, "gold.sales")
    assert found is not None
    assert (found.owner, found.freshness_hours, found.has_words) == ("finance", 6, False)
    _save(tmp_path, WordsFor(**table, freshness_hours=0))
    found = described(tmp_path, "gold.sales")
    assert found is not None
    assert (found.owner, found.freshness_hours) == ("finance", None)


@pytest.mark.parametrize("hours", ["0", "-1", "1.5", "'6'", "true"])
def test_a_limit_is_a_whole_number_of_hours(tmp_path: Path, hours: str) -> None:
    (tmp_path / "descriptions").mkdir()
    path = tmp_path / "descriptions/a.yml"
    path.write_text(f"table: gold.sales\nfreshness_hours: {hours}\n")
    with pytest.raises(PhloConfigError, match="a.yml is not right"):
        read_descriptions(tmp_path)


def test_a_models_words_stay_with_it_when_its_owner_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Models:
        def plan_descriptions(
            self, project: Path, several: list[WordsFor]
        ) -> tuple[list[PlannedFile], list[WordsFor]]:
            return [PlannedFile("models/sales.yml", str(one.description)) for one in several], []

    entry_point = SimpleNamespace(load=lambda: Models)
    monkeypatch.setattr("phlo.installed_packages.entry_points", lambda group: [entry_point])
    model = {"table": "gold.sales", "asset": "sales", "model_file": "models/sales.sql"}

    (owner,) = plan_words(tmp_path, [WordsFor(**model, owner="finance")])
    assert owner == PlannedFile(
        "descriptions/gold.sales.yml", "table: gold.sales\nowner: finance\n"
    )
    path = tmp_path / owner.path
    path.parent.mkdir()
    path.write_text(owner.content)
    # The file that names the owner does not take the words over.
    (words,) = plan_words(tmp_path, [WordsFor(**model, description="Sales.")])
    assert words == PlannedFile("models/sales.yml", "Sales.")
    path.write_text("table: gold.sales\nowner: ''\n")
    assert plan_words(tmp_path, [WordsFor(**model, description="Sales.")]) == [words]
    both = plan_words(tmp_path, [WordsFor(**model, description="Sales.", owner="ada")])
    assert {file.path for file in both} == {"models/sales.yml", "descriptions/gold.sales.yml"}


def test_a_table_is_turned_off_and_on(tmp_path: Path) -> None:
    table = {"table": "gold.sales", "asset": "sales"}
    assert _save(tmp_path, WordsFor(**table, turned_off=True)) == (
        "table: gold.sales\nturned_off: true\n"
    )
    _save(tmp_path, WordsFor(**table, owner="finance"))
    found = described(tmp_path, "gold/sales")
    assert found is not None
    assert (found.owner, found.turned_off, found.has_words) == ("finance", True, False)
    assert _save(tmp_path, WordsFor(**table, turned_off=False)) == (
        "table: gold.sales\nowner: finance\nturned_off: false\n"
    )


@pytest.mark.parametrize("line", ["turned_off: 'yes'", "turned_off: 1", "off: true"])
def test_off_is_true_or_false(tmp_path: Path, line: str) -> None:
    (tmp_path / "descriptions").mkdir()
    (tmp_path / "descriptions/a.yml").write_text(f"table: gold.sales\n{line}\n")
    with pytest.raises(PhloConfigError, match="a.yml is not right"):
        read_descriptions(tmp_path)


def test_a_domain_is_named_and_taken_off(tmp_path: Path) -> None:
    table = {"table": "gold.sales", "asset": "sales"}
    assert _save(tmp_path, WordsFor(**table, domain="Shop")) == "table: gold.sales\ndomain: Shop\n"
    _save(tmp_path, WordsFor(**table, owner="finance"))
    found = described(tmp_path, "gold.sales")
    assert found is not None
    assert (found.owner, found.domain) == ("finance", "Shop")
    _save(tmp_path, WordsFor(**table, domain=""))
    found = described(tmp_path, "gold.sales")
    assert found is not None
    assert (found.owner, found.domain) == ("finance", None)
