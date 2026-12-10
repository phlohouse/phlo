"""phlo-files' own workflow checks, run through phlo's shared workflow validation."""

from __future__ import annotations

from pathlib import Path

from phlo.workflow_validation import check_workflow_file


def _write(root: Path, body: str) -> Path:
    path = root / "workflows" / "ingestion" / "docs" / "inbox_files.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("import phlo\n\n" + body + "\n", encoding="utf-8")
    return path


def test_missing_folder_is_a_warning(tmp_path) -> None:
    path = _write(
        tmp_path, "@phlo.ingest.files(name='inbox', location='inbox')\ndef inbox():\n    pass"
    )

    check = check_workflow_file(path)

    assert check.valid
    assert [finding.text() for finding in check.warnings] == [
        "files_inbox: The folder inbox does not exist yet; nothing is catalogued until it does."
    ]
    (tmp_path / "inbox").mkdir()
    assert not check_workflow_file(path).findings


def test_set_secret_is_not_reported(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("INBOX_CHECK_PASSWORD", "x")
    path = _write(
        tmp_path,
        "@phlo.ingest.files(name='inbox', location='sftp://u@host/out', "
        "credentials={'password': '${INBOX_CHECK_PASSWORD}'})\ndef inbox():\n    pass",
    )

    assert not check_workflow_file(path).findings


def test_invalid_declaration_is_an_error(tmp_path) -> None:
    path = _write(
        tmp_path,
        "@phlo.ingest.files(name='inbox', location='ftp://host/x')\ndef inbox():\n    pass",
    )

    check = check_workflow_file(path)

    assert not check.valid
    assert "unsupported location scheme" in check.errors[0].message
