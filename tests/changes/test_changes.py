"""A change is kept apart from the project, copied for a try, put live and undone."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from phlo.changes import copy_of_project, live, model_files, records, words
from phlo.changes.records import Asked, Change, ChangedFile, Decision
from phlo.config.project_file import read_project_document
from phlo.config.workspace_files import read_workspace_document
from phlo.exceptions import PhloConfigError
from tests.changes.conftest import AFTER, BEFORE, MODEL, a_change


def _approved(change: Change, digest: str | None = None) -> None:
    change.asked = Asked(by="ann", at=records.now(), digest=change.digest)
    change.decision = Decision(
        by="ben", at=records.now(), digest=digest or change.digest, approved=True
    )


def test_a_change_is_kept_without_touching_the_model(root: Path) -> None:
    first, second = a_change(root), a_change(root)
    assert (first.id, second.id) == ("orders-1", "orders-2")
    assert {change.id for change in records.everything(root)} == {"orders-1", "orders-2"}
    assert records.get(root, "orders-1") == first
    assert (root / MODEL).read_text() == BEFORE
    with pytest.raises(PhloConfigError, match="orders-9"):
        records.get(root, "orders-9")


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_a_link_among_the_changes_leads_nowhere(root: Path) -> None:
    change = a_change(root)
    folder = root / records.WRITTEN
    elsewhere = root / "elsewhere.json"
    (folder / f"{change.id}.json").rename(elsewhere)
    (folder / f"{change.id}.json").symlink_to(elsewhere)
    assert records.find(root, change.id) is None
    assert records.everything(root) == []


def test_where_a_change_stands(root: Path) -> None:
    change = a_change(root)
    assert records.state_of(change, None) == "draft"
    _approved(change)
    assert records.state_of(change, None) == "approved"
    # An approval holds for the text the reviewer saw and for no other.
    change.files[0].content = "select 3 as id\n"
    assert records.state_of(change, None) == "review"


@pytest.mark.parametrize(
    "path",
    [
        "workflows/ingestion/orders.sql",
        "workflows/transforms/dbt/models/hook.py",
        "workflows/transforms/dbt/models/../../../x.sql",
        "workflows/transforms/dbt/models/.hidden/x.sql",
        "/etc/x.sql",
        "phlo.yaml",
        "workflows\\transforms\\dbt\\models\\x.sql",
    ],
)
def test_a_change_can_only_write_the_models_text_files(root: Path, path: str) -> None:
    with pytest.raises(PhloConfigError, match="cannot write"):
        model_files.checked_path(root, path)
    change = a_change(root, ChangedFile(path=path, before=None, content="x"))
    with pytest.raises(PhloConfigError), copy_of_project.with_change(root, change):
        pass
    with pytest.raises(PhloConfigError):
        live.put_live(root, change, by="ann")


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_a_change_cannot_write_settings_that_phlo_yaml_includes(root: Path) -> None:
    folder = Path(MODEL).parent.as_posix()
    (root / "phlo.yaml").write_text(f"name: shop\ninclude: [{folder}/shop*.yaml]\n")
    (root / folder / "shop.yaml").write_text("wap: {enabled: true}\n")
    # Also one that is not there yet, since the pattern would bring it in.
    for name in ("shop.yaml", "shop_hooks.yaml"):
        with pytest.raises(PhloConfigError, match="cannot write"):
            model_files.checked_path(root, f"{folder}/{name}")
    assert model_files.checked_path(root, f"{folder}/orders.yaml")


def test_a_link_cannot_lead_a_change_out_of_the_models(root: Path) -> None:
    (root / "secret").mkdir()
    models = root / "workflows/transforms/dbt/models"
    (models / "out").symlink_to(root / "secret")
    (models / "file.sql").symlink_to(root / "secret/x.sql")
    # A try's copy keeps this link too, and would write into the project through it.
    (models / "more").mkdir()
    (models / "inside").symlink_to(models / "more")
    for path in ("out/x.sql", "file.sql", "inside/x.sql"):
        with pytest.raises(PhloConfigError):
            model_files.checked_path(root, f"workflows/transforms/dbt/models/{path}")


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_the_copy_has_the_change_and_shares_the_rest(root: Path) -> None:
    (root / "workflows/__pycache__").mkdir()
    change = a_change(root)
    with copy_of_project.with_change(root, change) as copy:
        assert (copy / MODEL).read_text() == AFTER
        assert (copy / "phlo.yaml").is_symlink()
        (copy / ".phlo/seen").touch()
        (copy / "workflows/made").touch()
        assert not (copy / "workflows/__pycache__").exists()
        said = copy_of_project.environment(
            root,
            copy,
            {
                "HOME": "/root",
                "PYTHONPATH": f"/x{os.pathsep}{root}",
                "DBT": f"{root}/workflows/dbt",
            },
        )
        assert said == {
            "HOME": "/root",
            "PYTHONPATH": f"/x{os.pathsep}{copy}",
            "DBT": f"{copy}/workflows/dbt",
            "PHLO_PROJECT_PATH": str(copy),
        }
    assert not copy.exists()
    assert (root / MODEL).read_text() == BEFORE
    assert (root / ".phlo/seen").exists()
    assert not (root / "workflows/made").exists()


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_the_copy_can_read_settings_in_files_of_their_own(root: Path) -> None:
    (root / "phlo.yaml").write_text("name: shop\ninclude: [extra.yaml]\n")
    (root / "extra.yaml").write_text("description: a shop\n")
    (root / "access/tables").mkdir(parents=True)
    rule = "access_policies:\n- table: raw.orders\n  mask: {email: redact}\n"
    (root / "access/tables/orders.yaml").write_text(rule)
    (root / "phlo.toml").write_text("")
    (root / "contracts").mkdir()
    (root / "contracts/orders.toml").write_text('[contracts."raw.orders"]\n')

    with copy_of_project.with_change(root, a_change(root)) as copy:
        assert read_project_document(copy) == read_project_document(root)
        assert "raw.orders" in read_workspace_document(copy)["contracts"]


def test_live_and_back_again(root: Path) -> None:
    new = "workflows/transforms/dbt/models/queries/refunds.sql"
    change = a_change(
        root,
        ChangedFile(path=MODEL, before=BEFORE, content=AFTER),
        ChangedFile(path=new, before=None, content="select 1\n"),
    )
    live.check_ready(root, change, review_required=False)
    outcome = live.put_live(root, change, by="ben")
    assert ((root / MODEL).read_text(), (root / new).read_text()) == (AFTER, "select 1\n")
    assert records.state_of(change, records.outcome(root, change.id)) == "live"
    with pytest.raises(PhloConfigError, match="cannot go live"):
        live.check_ready(root, change, review_required=False)

    live.undo(root, live.check_undo(root, outcome, change.id), by="ann")
    assert (root / MODEL).read_text() == BEFORE
    assert not (root / new).exists()
    assert records.state_of(change, records.outcome(root, change.id)) == "undone"
    with pytest.raises(PhloConfigError, match="cannot be undone"):
        live.check_undo(root, records.outcome(root, change.id), change.id)


def test_an_undo_nobody_can_write_down_leaves_the_change_live(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    change = a_change(root)
    outcome = live.put_live(root, change, by="ann")

    def full(*_: object) -> None:
        raise OSError("No space left on device")

    with monkeypatch.context() as broken:
        broken.setattr(records, "keep", full)
        with pytest.raises(OSError, match="No space"):
            live.undo(root, live.check_undo(root, outcome, change.id), by="ann")
    assert (root / MODEL).read_text() == AFTER
    found = records.outcome(root, change.id)
    live.undo(root, live.check_undo(root, found, change.id), by="ann")
    assert (root / MODEL).read_text() == BEFORE


def test_nothing_is_written_over_someone_elses_work(root: Path) -> None:
    change = a_change(root)
    (root / MODEL).write_text("select 9\n")
    with pytest.raises(PhloConfigError) as refused:
        live.check_ready(root, change, review_required=False)
    assert "changed since this was written" in str(refused.value)

    (root / MODEL).write_text(BEFORE)
    outcome = live.put_live(root, change, by="ann")
    (root / MODEL).write_text("select 9\n")
    with pytest.raises(PhloConfigError, match="cannot be undone"):
        live.check_undo(root, outcome, change.id)
    assert (root / MODEL).read_text() == "select 9\n"


def test_all_files_are_written_or_none(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    change = a_change(root)
    monkeypatch.setattr(records, "keep", lambda *_: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError, match="full"):
        live.put_live(root, change, by="ann")
    assert (root / MODEL).read_text() == BEFORE


def test_a_project_can_require_a_review(root: Path) -> None:
    change = a_change(root)
    with pytest.raises(PhloConfigError) as refused:
        live.check_ready(root, change, review_required=True)
    assert "needs an approval first" in str(refused.value)
    _approved(change)
    live.check_ready(root, change, review_required=True)
    _approved(change, digest="0" * 64)
    with pytest.raises(PhloConfigError):
        live.check_ready(root, change, review_required=True)
    # What a reviewer sent back stays back, required or not.
    change.decision = Decision(by="ben", at=records.now(), digest=change.digest, approved=False)
    with pytest.raises(PhloConfigError, match="cannot go live"):
        live.check_ready(root, change, review_required=False)


def test_only_the_changed_files_are_committed(root: Path) -> None:
    def git(*arguments: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *arguments], check=True, capture_output=True, text=True
        ).stdout

    git("init", "--quiet")
    git("config", "user.name", "Ann")
    git("config", "user.email", "ann@example.com")
    git("add", MODEL, "phlo.yaml")
    git("commit", "--quiet", "-m", "start")
    (root / "phlo.yaml").write_text("name: other\n")
    change = a_change(root)
    live.put_live(root, change, by="ann")
    commit = live.commit(root, [file.path for file in change.files], "Count refunds too")
    assert git("show", "--name-only", "--format=%s", commit).split("\n\n") == [
        "Count refunds too",
        f"{MODEL}\n",
    ]
    assert "phlo.yaml" in git("status", "--porcelain")


def test_one_model_of_a_change_is_undone_and_the_rest_stays(root: Path) -> None:
    folder = "workflows/transforms/dbt/models/queries"
    change = a_change(
        root,
        ChangedFile(path=MODEL, before=BEFORE, content=AFTER),
        ChangedFile(path=f"{folder}/refunds.sql", before=None, content="x\n", model="refunds"),
        ChangedFile(path=f"{folder}/refunds.yml", before=None, content="a: 1\n", model="refunds"),
    )
    change.also = ["refunds"]
    assert words.models_to_build(change) == ["orders", "refunds"]
    outcome = live.put_live(root, change, by="ann")

    live.undo(root, live.check_undo(root, outcome, change.id, "refunds"), by="ben", model="refunds")
    assert not (root / folder / "refunds.sql").exists()
    assert (root / MODEL).read_text() == AFTER
    found = records.outcome(root, change.id)
    assert found and records.state_of(change, found) == "live"
    assert found.undone_models["refunds"].by == "ben"
    for model in ("refunds", "other"):
        with pytest.raises(PhloConfigError, match="cannot be undone"):
            live.check_undo(root, found, change.id, model)

    # Someone makes a file with that name again: the rest can still be undone.
    (root / folder / "refunds.sql").write_text("select 7\n")
    live.undo(root, live.check_undo(root, found, change.id), by="ann")
    assert (root / MODEL).read_text() == BEFORE
    assert (root / folder / "refunds.sql").read_text() == "select 7\n"
    assert records.state_of(change, records.outcome(root, change.id)) == "undone"


def test_what_is_left_out_is_kept_and_is_no_part_of_the_text(root: Path) -> None:
    change = a_change(root)
    digest = change.digest
    file = ChangedFile(path=MODEL.replace("orders", "refunds"), before=None, content="x\n")
    change.left_out = [records.LeftOut(model="refunds", files=[file])]
    records.write(root, change)
    found = records.get(root, change.id)
    assert (found.digest, found.models) == (digest, ["orders"])
    assert found.left_out[0].files == [file]
