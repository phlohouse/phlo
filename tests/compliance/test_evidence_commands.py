"""``phlo compliance``: what an auditor's evidence pack holds, and when it does not verify."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from phlo.cli.commands import compliance
from phlo.cli.main import cli
from phlo.plugins.observatory_settings import StorageUnavailableError

KEY = "k" * 40


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_EVIDENCE_HMAC_KEY", KEY)
    monkeypatch.delenv("PHLO_AUDIT_HMAC_KEY", raising=False)
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / "audit.jsonl").write_text('{"event": "sign_in"}\n\n{"event": "sign_out"}\n')
    (tmp_path / "signed.jsonl").write_text('{"signature": "s1"}\n')
    (tmp_path / "system.json").write_text('{"phlo_version": "1"}')
    return tmp_path


def _phlo(*arguments: str) -> Result:
    return CliRunner().invoke(cli, ["compliance", *arguments])


def _export(*more: str) -> Result:
    files = ("--audit-records", "audit.jsonl", "--manifest", "system.json")
    return _phlo("export-evidence", "-o", "out/pack.zip", "--created-by", "ana", *files, *more)


def test_a_pack_holds_the_records_and_verifies(folder: Path) -> None:
    said = _export("--signatures", "signed.jsonl", "--domain", "sox", "-d", "Q4")
    assert said.exit_code == 0, said.output
    assert "Made the evidence pack\n\n  File      out/pack.zip" in said.output
    assert "Records   2" in said.output
    with zipfile.ZipFile(folder / "out/pack.zip") as pack:
        everything = b"\n".join(pack.read(name) for name in pack.namelist()).decode()
        manifest = json.loads(pack.read("manifest.json"))
    for held in ("sign_in", "sign_out", '"s1"', "phlo_version"):
        assert held in everything
    assert (manifest["created_by"], manifest["compliance_domain"], manifest["description"]) == (
        "ana",
        "sox",
        "Q4",
    )

    checked = _phlo("verify-evidence", "out/pack.zip")
    assert checked.exit_code == 0, checked.output
    assert "out/pack.zip is as it was signed" in checked.output
    assert f"Pack      {manifest['pack_id']}" in checked.output
    assert (
        "Records   2" in checked.output and f"Files     {manifest['file_count']}" in checked.output
    )


def test_programs_get_the_same_answers(folder: Path) -> None:
    made = _export("--signatures", "signed.jsonl", "--json")
    assert made.exit_code == 0, made.output
    data = json.loads(made.stdout)["data"]
    assert (data["path"], data["records"]) == ("out/pack.zip", 2)
    checked = _phlo("verify-evidence", "out/pack.zip", "--json")
    assert checked.exit_code == 0
    said = json.loads(checked.stdout)["data"]
    assert (said["valid"], said["pack_id"], said["record_count"]) == (True, data["pack_id"], 2)


@pytest.mark.parametrize("as_json", [False, True])
def test_a_changed_pack_does_not_verify(folder: Path, as_json: bool) -> None:
    assert _export("--without-signatures").exit_code == 0
    pack = folder / "out/pack.zip"
    with zipfile.ZipFile(pack) as whole:
        files = {name: whole.read(name) for name in whole.namelist()}
    changed = next(name for name, content in files.items() if b"sign_out" in content)
    files[changed] = files[changed].replace(b"sign_out", b"nothing!")
    with zipfile.ZipFile(pack, "w") as written:
        for name, content in files.items():
            written.writestr(name, content)

    checked = _phlo("verify-evidence", str(pack), *(["--json"] if as_json else []))
    assert checked.exit_code == 1
    if as_json:
        answer = json.loads(checked.output)
        assert answer["data"]["valid"] is False
        assert "did not verify" in str(answer)
    else:
        assert "cannot be trusted" in checked.stderr and "valid:" not in checked.output


def test_a_pack_of_another_key_and_one_without_a_signature(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _export("--without-signatures").exit_code == 0
    monkeypatch.setenv("PHLO_EVIDENCE_HMAC_KEY", "o" * 40)
    other = _phlo("verify-evidence", "out/pack.zip")
    assert other.exit_code == 1 and "Key identifier mismatch" in other.stderr

    with zipfile.ZipFile(folder / "old.zip", "w") as pack:
        pack.writestr("manifest.json", "{}")
        pack.writestr("checksums.json", "{}")
    unsigned = _phlo("verify-evidence", "old.zip")
    assert unsigned.exit_code == 1
    assert (
        "old.zip cannot be trusted\n\n  Because   It has no signature (format version 1)"
        in unsigned.stderr
    )


def test_without_a_key_nothing_is_written(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHLO_EVIDENCE_HMAC_KEY")
    refused = _export("--without-signatures")
    assert refused.exit_code == 1 and "The evidence pack was not made" in refused.stderr
    assert not (folder / "out/pack.zip").exists()


@pytest.mark.parametrize("option", ["--audit-records", "--signatures", "--manifest"])
def test_a_file_that_is_no_json_is_refused(folder: Path, option: str) -> None:
    (folder / "bad").write_text("{not json\n")
    refused = _export("--signatures", "signed.jsonl", option, "bad")
    assert refused.exit_code == 1 and "The evidence could not be read" in refused.stderr
    assert option == "--manifest" or "bad is not JSON lines" in refused.stderr
    assert not (folder / "out").exists()


def _signatures(pack: Path) -> str:
    with zipfile.ZipFile(pack) as held:
        return "".join(held.read(name).decode() for name in held.namelist() if "signatures" in name)


def test_the_signatures_come_from_the_database_the_project_has(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Authority:
        def every_signature(self) -> list[dict[str, str]]:
            return [{"signature": "from-the-database"}]

    class Storage:
        observatory_settings_backend = "sqlite"

    monkeypatch.setattr(compliance, "IdentityAuthority", Authority)
    monkeypatch.setattr(compliance, "ObservatorySettingsStorageConfig", Storage)
    assert _export().exit_code == 0
    assert "from-the-database" not in _signatures(folder / "out/pack.zip")
    monkeypatch.setattr(Storage, "observatory_settings_backend", "postgres")
    assert _export().exit_code == 0
    assert "from-the-database" in _signatures(folder / "out/pack.zip")
    assert _export("--without-signatures").exit_code == 0
    assert "from-the-database" not in _signatures(folder / "out/pack.zip")

    def down(self: Authority) -> list[dict[str, str]]:
        raise StorageUnavailableError("no connection")

    monkeypatch.setattr(Authority, "every_signature", down)
    refused = _export()
    assert refused.exit_code == 1
    assert "no connection" in refused.stderr and "--without-signatures" in refused.stderr


def test_the_pack_says_when_the_log_is_empty(folder: Path) -> None:
    (folder / "audit.jsonl").write_text("\n")
    said = _export("--without-signatures")
    assert said.exit_code == 0 and "The audit log has no records" in said.stderr


def test_this_installation_describes_itself(folder: Path) -> None:
    said = compliance._this_system()
    assert said["phlo_version"] == said["packages"]["phlo"]
    assert said["regulated"] is False
