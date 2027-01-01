"""Fold per-change release notes into CHANGELOG.md the way the ReleaseX PR does."""

import importlib
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
transformer = importlib.import_module("release_changes_transformer")
publish = importlib.import_module("release_publish")

RELEASED = "## [phlo 0.19.0 + 39 packages] - 2026-11-15\n\n### Added\n- phlo: older (#1)\n"


def project(tmp_path: Path, notes: dict[str, str], unreleased: str = "") -> Path:
    (tmp_path / "changes").mkdir()
    (tmp_path / "changes" / "README.md").write_text("# How to write a note\n\nnot a note\n")
    for name, text in notes.items():
        (tmp_path / "changes" / name).write_text(text)
    (tmp_path / "CHANGELOG.md").write_text(f"## [Unreleased]\n\n{unreleased}{RELEASED}")
    return tmp_path


def run_transformer(root: Path, monkeypatch, capsys) -> dict:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"schema_version": 1})))
    assert transformer.main([], root=root) == 0
    return json.loads(capsys.readouterr().out)


def test_notes_fold_into_the_release_section_and_reach_the_release_body(
    tmp_path, monkeypatch, capsys
) -> None:
    root = project(
        tmp_path,
        {
            "b-retention.md": "### Added\n- phlo: retention\n  over two lines\n### Fixed\n- phlo: b fix\n",
            "a-masks.md": "### Added\n- phlo-trino: masks\n",
        },
    )
    result = run_transformer(root, monkeypatch, capsys)
    assert result == {
        "schema_version": 1,
        "changed_files": ["CHANGELOG.md", "changes/a-masks.md", "changes/b-retention.md"],
    }
    assert sorted(path.name for path in (root / "changes").iterdir()) == ["README.md"]
    folded = (root / "CHANGELOG.md").read_text()
    assert folded == (
        "## [Unreleased]\n\n"
        "### Release notes\n\n"
        "#### Added\n- phlo-trino: masks\n- phlo: retention\n  over two lines\n\n"
        "#### Fixed\n- phlo: b fix\n\n" + RELEASED
    )

    # ReleaseX then inserts its generated section below the first line (as on
    # the 0.19.0 and 0.20.0 release PRs), so the notes end up in that section.
    first, _, rest = folded.partition("\n\n")
    generated = (
        "## [phlo 0.20.0 + 39 packages] - 2026-12-05\n\n### Added\n- phlo: generated (#2)\n\n"
    )
    (root / "CHANGELOG.md").write_text(f"{first}\n\n{generated}{rest}")
    notes = publish.release_notes(
        SimpleNamespace(version="0.20.0", tag="v0.20.0"),
        root / "CHANGELOG.md",
        tmp_path / "notes.md",
    )
    assert "- phlo: generated (#2)" in notes.read_text()
    assert "#### Fixed\n- phlo: b fix" in notes.read_text()
    assert "older" not in notes.read_text()


def test_no_notes_changes_nothing(tmp_path, monkeypatch, capsys) -> None:
    root = project(tmp_path, {})
    before = (root / "CHANGELOG.md").read_text()
    assert run_transformer(root, monkeypatch, capsys)["changed_files"] == []
    assert (root / "CHANGELOG.md").read_text() == before


def test_check_accepts_valid_notes_and_an_empty_unreleased_section(tmp_path, capsys) -> None:
    root = project(tmp_path, {"a.md": "### Security\n- phlo: fix\n"})
    assert transformer.main(["--check"], root=root) == 0
    assert "1 release note file(s) are valid" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("notes", "unreleased", "error"),
    [
        ({}, "### Added\n- phlo: edited CHANGELOG.md directly\n\n", "Move them to a new file"),
        ({"a.md": "### Improved\n- x\n"}, "", "a.md:1: unknown section 'Improved'"),
        ({"a.md": "- x\n"}, "", "a.md:1: entry before any ### section heading"),
        ({"a.md": "### Added\nloose text\n"}, "", "a.md:2: expected '### Section'"),
        ({"a.md": "### Added\n"}, "", "a.md: no entries"),
    ],
)
def test_check_rejects_direct_changelog_edits_and_malformed_notes(
    tmp_path, capsys, notes, unreleased, error
) -> None:
    root = project(tmp_path, notes, unreleased)
    assert transformer.main(["--check"], root=root) == 1
    assert error in capsys.readouterr().err


def test_committed_notes_pass() -> None:
    assert transformer.main(["--check"]) == 0
