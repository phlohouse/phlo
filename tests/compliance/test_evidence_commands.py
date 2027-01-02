"""``phlo compliance``: what an auditor's evidence pack holds, and when it does not verify."""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from phlo.cli.commands import compliance
from phlo.cli.commands.evidence_database import DatabaseUnreadableError
from phlo.cli.main import cli
from phlo.compliance.evidence.database import read_local_runs
from phlo.run_evidence import PipelineRun, SQLiteRunEvidenceStore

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
    said = _export(
        "--without-database", "--signatures", "signed.jsonl", "--domain", "sox", "-d", "Q4"
    )
    assert said.exit_code == 0, said.output
    assert "Made the evidence pack\n\n  File         out/pack.zip" in said.output
    assert "Signatures   1" in said.output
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
        "Records   3" in checked.output and f"Files     {manifest['file_count']}" in checked.output
    )


def test_programs_get_the_same_answers(folder: Path) -> None:
    made = _export("--without-database", "--signatures", "signed.jsonl", "--json")
    assert made.exit_code == 0, made.output
    data = json.loads(made.stdout)["data"]
    assert (data["path"], data["records"]) == ("out/pack.zip", 3)
    checked = _phlo("verify-evidence", "out/pack.zip", "--json")
    assert checked.exit_code == 0
    said = json.loads(checked.stdout)["data"]
    assert (said["valid"], said["pack_id"], said["record_count"]) == (True, data["pack_id"], 3)


@pytest.mark.parametrize("as_json", [False, True])
def test_a_changed_pack_does_not_verify(folder: Path, as_json: bool) -> None:
    assert _export("--without-database").exit_code == 0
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
    assert _export("--without-database").exit_code == 0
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
    refused = _export("--without-database")
    assert refused.exit_code == 1 and "The evidence pack was not made" in refused.stderr
    assert not (folder / "out/pack.zip").exists()


@pytest.mark.parametrize("option", ["--audit-records", "--signatures", "--manifest"])
def test_a_file_that_is_no_json_is_refused(folder: Path, option: str) -> None:
    (folder / "bad").write_text("{not json\n")
    refused = _export("--without-database", "--signatures", "signed.jsonl", option, "bad")
    assert refused.exit_code == 1 and "The evidence could not be read" in refused.stderr
    assert option == "--manifest" or "bad is not JSON lines" in refused.stderr
    assert not (folder / "out").exists()


def _held(pack: Path) -> dict[str, str]:
    with zipfile.ZipFile(pack) as held:
        return {name: held.read(name).decode() for name in held.namelist()}


STORED = {
    "signed_audit": [{"surface": "phlo-api", "record_hash": "sealed-in-the-database"}],
    "chains": [{"surface": "phlo-api", "records": 1, "intact": True, "problem": None}],
    "signatures": [{"signature": "from-the-database"}],
    "runs": {"pipeline_run": [{"run_id": "r1"}], "run_stage": [{"stage": "a"}, {"stage": "b"}]},
}


def _stored(monkeypatch: pytest.MonkeyPatch, found: object) -> None:
    def read(project_id: str | None) -> object:
        assert project_id == "shop"
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(compliance, "read_project_database", read)


def test_what_the_database_holds_is_in_the_pack(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stored(monkeypatch, STORED)
    made = _phlo("export-evidence", "-o", "pack.zip", "--created-by", "ana", "--json")
    assert made.exit_code == 0, made.output
    held = _held(folder / "pack.zip")
    assert "sealed-in-the-database" in held["signed_audit_log.jsonl"]
    assert "from-the-database" in held["signatures.jsonl"]
    assert "r1" in held["runs/pipeline_run.jsonl"]
    assert len(held["runs/run_stage.jsonl"].splitlines()) == 2
    contents = {
        "database": "read",
        "audit_records": 0,
        "signed_audit_log": {"records": 1, "chains": STORED["chains"]},
        "signatures": 1,
        "runs": {"pipeline_run": 1, "run_stage": 2},
    }
    assert json.loads(held["contents.json"]) == contents
    said = json.loads(made.stdout)["data"]
    assert (said["contents"], said["records"]) == (contents, 5)
    assert _phlo("verify-evidence", "pack.zip").exit_code == 0


@pytest.mark.parametrize(
    ("found", "arguments", "said"),
    [(None, (), "none"), (RuntimeError("not asked"), ("--without-database",), "left out")],
)
def test_a_pack_says_what_it_lacks(
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    found: object,
    arguments: tuple[str, ...],
    said: str,
) -> None:
    _stored(monkeypatch, found)
    assert _export(*arguments).exit_code == 0
    held = _held(folder / "out/pack.zip")
    assert json.loads(held["contents.json"])["database"] == said
    assert not [name for name in held if name.startswith(("runs/", "signed_", "signatures"))]


def test_a_database_that_cannot_be_read_stops_the_export(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stored(monkeypatch, DatabaseUnreadableError("no connection"))
    refused = _export()
    assert refused.exit_code == 1
    assert "no connection" in refused.stderr and "--without-database" in refused.stderr
    assert not (folder / "out/pack.zip").exists()


@pytest.mark.parametrize(
    ("intact", "said"), [(False, "was changed after it was written"), (None, "unchecked")]
)
def test_a_signed_log_that_is_not_intact_is_said_aloud(
    folder: Path, monkeypatch: pytest.MonkeyPatch, intact: bool | None, said: str
) -> None:
    chain = {"surface": "phlo-api", "records": 1, "intact": intact, "problem": "Because"}
    _stored(monkeypatch, {**STORED, "chains": [chain]})
    made = _phlo("export-evidence", "-o", "pack.zip", "--created-by", "ana")
    assert made.exit_code == 0
    assert said in " ".join(made.stderr.split())


def test_run_records_of_the_file_and_the_database_are_there_once(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SQLiteRunEvidenceStore(folder / ".phlo/run-evidence.sqlite")
    now = datetime(2027, 1, 2, tzinfo=UTC)
    for project, run in (("shop", "here"), ("shop", "both"), ("other", "not-ours")):
        store.append_pipeline_run(PipelineRun(project_id=project, run_id=run, started_at=now))
    store.close()
    both = [
        run
        for run in read_local_runs(folder / ".phlo/run-evidence.sqlite", "shop")["pipeline_run"]
        if "both" in json.dumps(run)
    ]
    _stored(monkeypatch, {**STORED, "runs": {"pipeline_run": both}})
    assert _export().exit_code == 0
    runs = _held(folder / "out/pack.zip")["runs/pipeline_run.jsonl"]
    assert len(runs.splitlines()) == 2
    assert "here" in runs and "not-ours" not in runs


def test_the_pack_says_when_the_log_is_empty(folder: Path) -> None:
    (folder / "audit.jsonl").write_text("\n")
    said = _export("--without-database")
    assert said.exit_code == 0 and "The audit log has no records" in said.stderr


def test_this_installation_describes_itself(folder: Path) -> None:
    said = compliance._this_system()
    assert said["phlo_version"] == said["packages"]["phlo"]
    assert said["regulated"] is False


def test_a_broken_file_with_run_records_stops_the_export(folder: Path) -> None:
    path = folder / ".phlo/run-evidence.sqlite"
    path.parent.mkdir(exist_ok=True)
    path.write_text("not a database, and long enough to be looked at as one" * 20)
    said = _export("--without-database")
    assert said.exit_code == 1
    assert "run-evidence.sqlite cannot be read: file is not a database" in said.output
    assert not (folder / "out/pack.zip").exists()
