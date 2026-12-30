"""Exercise the repository's Markdown-link and ADR-index checks."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_adr_index = load_script("check_adr_index")
check_markdown_links = load_script("check_markdown_links")
check_vocabulary = load_script("check_vocabulary")


def write_adr(directory: Path, number: str, status: str | None = "Accepted", slug="test") -> None:
    record = directory / f"{number}-{slug}.md"
    status_section = f"## Status\n\n**{status}**\n" if status else "## Context\n"
    record.write_text(f"# ADR {number}: Test {slug}\n\n{status_section}")


@pytest.fixture
def decisions(tmp_path: Path, monkeypatch) -> Path:
    directory = tmp_path / "decisions"
    directory.mkdir()
    index = directory / "index.md"
    index.write_text(f"# ADRs\n\n{check_adr_index.TABLE_MARKER}\n")
    monkeypatch.setattr(check_adr_index, "DECISIONS", directory)
    monkeypatch.setattr(check_adr_index, "INDEX", index)
    return directory


def test_adr_check_accepts_unique_records_with_statuses(decisions, capsys) -> None:
    write_adr(decisions, "0001")
    write_adr(decisions, "0002", "Superseded")
    assert check_adr_index.main([]) == 0
    assert "unique numbers and recognised statuses (2 records)" in capsys.readouterr().out
    # The check never rewrites the committed index.
    assert "| ADR |" not in (decisions / "index.md").read_text()


def test_adr_write_renders_the_table_from_the_records(decisions) -> None:
    write_adr(decisions, "0002", "Accepted. Historical (2026-11-20): a UI feature")
    write_adr(decisions, "0001", "Accepted. Sections 3 are superseded by ADR 0002")
    write_adr(decisions, "0003", "Superseded")
    assert check_adr_index.main(["--write"]) == 0
    assert (decisions / "index.md").read_text() == (
        "# ADRs\n\n"
        "| ADR | Title | Status |\n"
        "| --- | --- | --- |\n"
        "| [0001](0001-test.md) | ADR 0001: Test test | Accepted, superseded in part |\n"
        "| [0002](0002-test.md) | ADR 0002: Test test | Accepted (historical) |\n"
        "| [0003](0003-test.md) | ADR 0003: Test test | Superseded |\n"
    )


def test_adr_check_rejects_a_number_two_pull_requests_both_took(decisions, capsys) -> None:
    write_adr(decisions, "0086", slug="opt-in-sign-in")
    write_adr(decisions, "0086", slug="read-only-query-per-engine")
    assert check_adr_index.main([]) == 1
    assert (
        "ADR number 0086 is used by 0086-opt-in-sign-in.md, 0086-read-only-query-per-engine.md"
        in capsys.readouterr().err
    )


def test_adr_check_rejects_a_record_without_status(decisions, capsys) -> None:
    write_adr(decisions, "0001", status=None)
    assert check_adr_index.main([]) == 1
    assert "ADR 0001 has no recognised status" in capsys.readouterr().err


def test_adr_check_requires_the_table_marker(decisions, capsys) -> None:
    write_adr(decisions, "0001")
    (decisions / "index.md").write_text("# ADRs\n")
    assert check_adr_index.main([]) == 1
    assert "no <!-- adr-table --> line" in capsys.readouterr().err


def test_committed_adr_records_pass() -> None:
    assert check_adr_index.main([]) == 0


def test_markdown_links_accepts_relative_fragment_and_ignores_fences_and_external_urls(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "guide.md"
    target = tmp_path / "target.md"
    target.write_text("# Valid heading\n")
    source.write_text(
        "# Source heading\n\n"
        "[local](target.md#valid-heading)\n"
        "[same page](#source-heading)\n"
        "[external](https://example.com/missing.md#not-a-heading)\n"
        "```md\n[ignored](missing.md#bad)\n```\n"
    )
    monkeypatch.setattr(check_markdown_links, "ROOT", tmp_path)
    monkeypatch.setattr(check_markdown_links, "markdown_files", lambda: [source])

    assert check_markdown_links.main() == 0
    assert "All tracked Markdown links resolve" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("link", "expected_error"),
    [
        ("[missing](missing.md)", "target does not exist"),
        ("[bad anchor](target.md#missing)", "heading #missing does not exist"),
        ("[missing same-page anchor](#missing)", "heading #missing does not exist"),
    ],
)
def test_markdown_links_rejects_broken_relative_targets_and_fragments(
    tmp_path, monkeypatch, capsys, link, expected_error
) -> None:
    source = tmp_path / "guide.md"
    (tmp_path / "target.md").write_text("# Present heading\n")
    source.write_text(f"# Present heading\n\n{link}")
    monkeypatch.setattr(check_markdown_links, "ROOT", tmp_path)
    monkeypatch.setattr(check_markdown_links, "markdown_files", lambda: [source])

    assert check_markdown_links.main() == 1
    assert expected_error in capsys.readouterr().err


def test_markdown_links_find_broken_link_between_separate_fences(
    tmp_path, monkeypatch, capsys
) -> None:
    source = tmp_path / "guide.md"
    source.write_text("```md\nexample\n```\n[broken](missing.md)\n```md\nexample\n```\n")
    monkeypatch.setattr(check_markdown_links, "ROOT", tmp_path)
    monkeypatch.setattr(check_markdown_links, "markdown_files", lambda: [source])

    assert check_markdown_links.main() == 1
    assert "missing.md: target does not exist" in capsys.readouterr().err


def test_missing_images_are_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source.md"
    source.write_text("![A diagram](images/missing.svg)\n", encoding="utf-8")
    monkeypatch.setattr(check_markdown_links, "ROOT", tmp_path)
    monkeypatch.setattr(check_markdown_links, "markdown_files", lambda: [source])

    assert check_markdown_links.main() == 1

    (tmp_path / "images").mkdir()
    (tmp_path / "images" / "missing.svg").write_text("<svg/>", encoding="utf-8")

    assert check_markdown_links.main() == 0


def test_every_phlo_yaml_key_is_documented() -> None:
    from phlo.config_schema import ProjectConfig

    page = (ROOT / "docs/reference/configuration.md").read_text()
    names = {field.alias or name for name, field in ProjectConfig.model_fields.items()}
    assert not {name for name in names if f"`{name}" not in page}


def test_every_reference_page_is_in_the_menu_and_on_the_front_page() -> None:
    reference = ROOT / "docs/reference"
    pages = {path.stem for path in reference.glob("*.md")}
    assert pages == set(json.loads((reference / "meta.json").read_text())["pages"])
    front = (reference / "index.md").read_text()
    assert not {page for page in pages - {"index"} if f"({page}.md)" not in front}


def test_a_retired_word_is_named_with_what_replaced_it() -> None:
    found = check_vocabulary.retired_words(
        "Run `phlo materialize orders`.\nPut it in `workflows/ingestion/orders.py`.\n"
    )
    assert found == [
        (1, "phlo materialize", "phlo run"),
        (2, "workflows/", "domains/<name>/"),
    ]


def test_another_tools_own_word_is_not_a_retired_one() -> None:
    text = "A BigQuery dataset.\nSee .github/workflows/ci.yml.\nDagster materializations.\n"
    assert check_vocabulary.retired_words(text) == []


def test_a_command_or_option_with_its_old_name_is_found() -> None:
    text = (
        "phlo plugin install phlo-trino\n"
        "phlo plugin create mydb\n"
        "phlo wap approve r-1 --candidate abc\n"
        "phlo wap settle r-1 --not-published\n"
        "Phlo starts the lake.\n"
        "PhloConfigError, X-Phlo-Run and # Phlo shared layout v1\n"
        "Choose Ask phlo, or ask phlo to list them.\n"
    )
    found = check_vocabulary.retired_words(text)
    assert [(number, instead) for number, _word, instead in found] == [
        (1, "phlo packages"),
        (3, "--copy"),
        (4, "--live or --not-live"),
        (5, "phlo"),
        (5, "lakehouse, or a lake"),
        (7, "Flo, or Ask Flo on a button"),
    ]


def test_catalog_is_a_retired_word_only_in_sentences() -> None:
    text = "The catalog lists tables.\n\nSet `the catalog`:\n\n```yaml\n# the catalog\n```\n"
    assert check_vocabulary.retired_words(text, prose=True) == [(1, "The catalog", "catalogue")]
    assert check_vocabulary.retired_words(text) == []


def test_no_retired_word_is_in_the_repository(capsys) -> None:
    assert check_vocabulary.main() == 0, capsys.readouterr().err
