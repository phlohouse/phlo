"""Stateful Hypothesis machine for backup capture, retention pruning, and restore."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

from phlo.backup import project_files, prune
from phlo.config_schema import BackupRetentionConfig

_MANAGED_FILES = (
    Path("phlo.yaml"),
    Path(".env"),
    Path(".phlo/state/records.json"),
    Path(".phlo/secrets/api.key"),
)
_FREE_TEXT_FILES = (
    Path(".env"),
    Path(".phlo/state/records.json"),
    Path(".phlo/secrets/api.key"),
)
_FILE_CONTENT = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-=:\n ",
    min_size=1,
    max_size=40,
)


class BackupLifecycleMachine(RuleBasedStateMachine):
    """Drive real project_files.backup/restore and prune.plan/apply_local against a small model."""

    def __init__(self, project_dir: Path) -> None:
        super().__init__()
        self.project_dir = project_dir
        (self.project_dir / ".phlo/backups").mkdir(parents=True, exist_ok=True)
        initial_yaml = "name: shop\n"
        (self.project_dir / "phlo.yaml").write_text(initial_yaml, encoding="utf-8")
        self.clock = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
        self.seq = 0
        # Model of live managed files: relative posix path -> text content.
        self.live_files: dict[str, str] = {"phlo.yaml": initial_yaml}
        # Model of backup sets on disk: backup_id -> metadata & exact file snapshot.
        self.backups: dict[str, dict[str, Any]] = {}
        self.protected: dict[str, str] = {}

    @rule(path=st.sampled_from(_FREE_TEXT_FILES), content=_FILE_CONTENT)
    def write_file(self, path: Path, content: str) -> None:
        target = self.project_dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        self.live_files[path.as_posix()] = content

    @rule(label=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-", min_size=1, max_size=16))
    def update_project_yaml(self, label: str) -> None:
        content = f"name: shop\ndescription: '{label}'\n"
        (self.project_dir / "phlo.yaml").write_text(content, encoding="utf-8")
        self.live_files["phlo.yaml"] = content

    @rule(path=st.sampled_from(_FREE_TEXT_FILES))
    def delete_file(self, path: Path) -> None:
        target = self.project_dir / path
        if target.exists():
            target.unlink()
        self.live_files.pop(path.as_posix(), None)

    @rule(advance_hours=st.integers(min_value=1, max_value=96))
    def take_backup(self, advance_hours: int) -> None:
        self.clock += timedelta(hours=advance_hours)
        self.seq += 1
        backup_id = f"{self.clock:%Y%m%dT%H%M%SZ}-{self.seq:06x}"
        set_dir = self.project_dir / ".phlo/backups" / backup_id
        evidence = project_files.backup(self.project_dir, _MANAGED_FILES, set_dir / "project")
        self.backups[backup_id] = {
            "backup_id": backup_id,
            "created_at": self.clock.isoformat(),
            "readable": True,
            "damaged": False,
            "evidence": evidence,
            "snapshot": dict(self.live_files),
        }

    @precondition(lambda self: bool(self.backups))
    @rule(data=st.data())
    def mark_damaged(self, data: st.DataObject) -> None:
        backup_id = data.draw(st.sampled_from(sorted(self.backups)))
        self.backups[backup_id]["damaged"] = True

    @precondition(lambda self: bool(self.backups))
    @rule(data=st.data())
    def toggle_upgrade_protection(self, data: st.DataObject) -> None:
        backup_id = data.draw(st.sampled_from(sorted(self.backups)))
        if backup_id in self.protected:
            del self.protected[backup_id]
        else:
            self.protected[backup_id] = f"upgrade u-{self.seq}"

    @precondition(lambda self: bool(self.backups))
    @rule(
        limits=st.one_of(
            st.tuples(st.integers(min_value=1, max_value=4), st.none()),
            st.tuples(st.none(), st.integers(min_value=1, max_value=10)),
            st.tuples(
                st.integers(min_value=1, max_value=4), st.integers(min_value=1, max_value=10)
            ),
        )
    )
    def run_prune(self, limits: tuple[int | None, int | None]) -> None:
        keep_last, keep_days = limits
        policy = BackupRetentionConfig(keep_last=keep_last, keep_days=keep_days)
        rows = [
            {
                "backup_id": meta["backup_id"],
                "created_at": meta["created_at"],
                "readable": meta["readable"],
                "damaged": meta["damaged"],
            }
            for meta in self.backups.values()
        ]
        pruned = prune.plan(rows, policy, now=self.clock, protected=self.protected)
        deleted = prune.apply_local(self.project_dir, pruned, progress=lambda _msg: None)

        assert set(deleted) == set(pruned.delete)
        # Protected sets and the newest whole set must never be deleted.
        whole = sorted(
            (bid for bid, meta in self.backups.items() if meta["readable"] and not meta["damaged"]),
            reverse=True,
        )
        if whole:
            assert whole[0] in pruned.keep
        for protected_id in self.protected:
            if protected_id in self.backups:
                assert protected_id in pruned.keep

        for bid in deleted:
            del self.backups[bid]
            self.protected.pop(bid, None)

    @precondition(
        lambda self: any(meta["readable"] and not meta["damaged"] for meta in self.backups.values())
    )
    @rule(data=st.data())
    def restore_backup(self, data: st.DataObject) -> None:
        whole = sorted(
            bid for bid, meta in self.backups.items() if meta["readable"] and not meta["damaged"]
        )
        backup_id = data.draw(st.sampled_from(whole))
        meta = self.backups[backup_id]
        set_dir = self.project_dir / ".phlo/backups" / backup_id
        project_files.restore(self.project_dir, set_dir / "project", meta["evidence"])
        self.live_files = dict(meta["snapshot"])
        # Verify restored files match the exact snapshot byte-for-byte.
        for path in _MANAGED_FILES:
            target = self.project_dir / path
            expected = self.live_files.get(path.as_posix())
            if expected is None:
                assert not target.exists(), f"{path} should be absent after restore"
            else:
                assert target.read_text(encoding="utf-8") == expected

    @invariant()
    def disk_matches_model(self) -> None:
        backups_root = self.project_dir / ".phlo/backups"
        on_disk = {p.name for p in backups_root.iterdir() if p.is_dir()}
        assert on_disk == set(self.backups)
        # Restore must never leave staging or set-aside leftovers behind.
        assert not (self.project_dir / ".phlo/restore.tmp").exists()
        assert not list(self.project_dir.rglob("*.before-restore.tmp"))


def test_backup_prune_restore_stateful_machine(tmp_path: Path) -> None:
    """Exercise arbitrary backup, mutation, prune, and restore sequences against disk."""
    run_number = 0

    def factory() -> BackupLifecycleMachine:
        nonlocal run_number
        run_number += 1
        root = tmp_path / f"run-{run_number}"
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        return BackupLifecycleMachine(root)

    examples = 25 if settings.default.max_examples <= 100 else settings.default.max_examples
    run_state_machine_as_test(
        factory,
        settings=settings(max_examples=examples, stateful_step_count=12),
    )
