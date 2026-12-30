"""Tests for the git version runs are marked with."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from phlo.runs.code_version import CodeVersion, from_attributes, read_code_version

if TYPE_CHECKING:
    from pathlib import Path


def _git(root: Path, *arguments: str) -> None:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    subprocess.run(["git", *identity, *arguments], cwd=root, check=True, capture_output=True)


def test_the_version_is_the_commit_with_its_tag_and_changes(tmp_path: Path) -> None:
    assert read_code_version(tmp_path) is None
    _git(tmp_path, "init", "--quiet")
    assert read_code_version(tmp_path) is None  # No commit yet.
    (tmp_path / "orders.py").write_text("one", encoding="utf-8")
    _git(tmp_path, "add", "--all")
    _git(tmp_path, "commit", "--quiet", "--message", "one")
    found = read_code_version(tmp_path)
    assert found is not None and found.label == found.commit[:10] and not found.modified

    _git(tmp_path, "tag", "v1")
    (tmp_path / "customers.py").write_text("new", encoding="utf-8")
    changed = read_code_version(tmp_path)
    assert changed is not None and changed.label == "v1 with uncommitted changes"
    assert changed.mark == f"{found.commit}-modified"
    assert from_attributes(changed.as_attributes()) == changed


def test_events_without_a_version_have_none() -> None:
    assert from_attributes({}) is None
    assert from_attributes({"code_version": "abc"}) == CodeVersion("abc")
