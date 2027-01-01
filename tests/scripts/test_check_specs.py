"""The TLA+ check covers every spec and refuses what it cannot check."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_specs


def test_every_spec_in_the_repository_is_checked() -> None:
    names = {path.stem for path in check_specs.specs()}
    assert {"OperationJournal", "WapLifecycle"} <= names


def test_a_spec_without_a_configuration_is_refused(tmp_path: Path) -> None:
    (tmp_path / "Queue.tla").touch()
    with pytest.raises(SystemExit, match=r"Queue\.tla has no Queue\.cfg"):
        check_specs.specs(tmp_path)


def test_an_empty_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="No TLA"):
        check_specs.specs(tmp_path)


def test_a_download_with_another_checksum_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = tmp_path / "fake.jar"
    fake.write_bytes(b"not TLC")
    monkeypatch.setattr(check_specs, "TLC_URL", fake.as_uri())
    with pytest.raises(SystemExit, match="expected checksum"):
        check_specs.tlc_jar(tmp_path / "cache")
    assert not list((tmp_path / "cache").glob("*.jar"))
