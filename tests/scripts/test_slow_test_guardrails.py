"""Tests for JUnit-driven SLOW_FILES refresh and slow-test budget guardrails."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_refresh_slow_files_aggregates_junit_and_rewrites_dict(tmp_path: Path) -> None:
    refresh = _load("refresh_slow_files")
    (tmp_path / "tests/cli").mkdir(parents=True)
    (tmp_path / "tests/cli/test_heavy.py").write_text("", encoding="utf-8")
    (tmp_path / "tests/cli/test_fast.py").write_text("", encoding="utf-8")

    report = tmp_path / "results.xml"
    report.write_text(
        '<testsuite name="pytest">'
        '<testcase classname="tests.cli.test_heavy" name="test_one" time="6.4"/>'
        '<testcase classname="tests.cli.test_heavy.TestSuite" name="test_two" time="5.2"/>'
        '<testcase classname="tests.cli.test_fast" name="test_quick" time="0.2"/>'
        "</testsuite>",
        encoding="utf-8",
    )

    totals = refresh.file_durations_from_junit([report], root=tmp_path)
    assert totals == pytest.approx({"tests/cli/test_heavy.py": 11.6, "tests/cli/test_fast.py": 0.2})
    # Unrounded threshold: 9.6s must not be included when min_seconds=10.0.
    assert refresh.compute_slow_files({"tests/cli/test_border.py": 9.6}, min_seconds=10.0) == {}
    slow = refresh.compute_slow_files(totals, min_seconds=10.0)
    assert slow == {"tests/cli/test_heavy.py": 12}

    sample_shard = 'SLOW_FILES = {\n    "old.py": 99,\n}\nPLAN_DIGEST = "x"\n'
    updated = refresh.update_ci_shard_source(sample_shard, slow)
    assert '"tests/cli/test_heavy.py": 12,' in updated
    assert '"old.py"' not in updated
    assert 'PLAN_DIGEST = "x"' in updated

    shard_file = tmp_path / "ci_shard.py"
    shard_file.write_text(sample_shard, encoding="utf-8")
    original_root = refresh.ROOT
    try:
        refresh.ROOT = tmp_path
        assert refresh.main([str(report), "--ci-shard", str(shard_file), "--write"]) == 0
    finally:
        refresh.ROOT = original_root
    assert '"tests/cli/test_heavy.py": 12,' in shard_file.read_text(encoding="utf-8")


def test_check_slow_tests_flags_tests_above_budget_and_respects_allowlist(tmp_path: Path) -> None:
    guard = _load("check_slow_tests")
    report = tmp_path / "unit.xml"
    report.write_text(
        '<testsuite name="pytest">'
        '<testcase classname="tests.cli.test_a" name="test_ok" time="0.5"/>'
        '<testcase classname="tests.cli.test_a" name="test_borderline" time="5.0"/>'
        '<testcase classname="tests.cli.test_a" name="test_slow" time="6.25"/>'
        "</testsuite>",
        encoding="utf-8",
    )

    assert guard.find_slow_tests([report], max_seconds=5.0) == [
        (6.25, "tests.cli.test_a::test_slow")
    ]
    # Bare test name must not suppress a slow test; require fully qualified classname::name.
    assert guard.find_slow_tests([report], max_seconds=5.0, allowlist={"test_slow"}) == [
        (6.25, "tests.cli.test_a::test_slow")
    ]
    assert (
        guard.find_slow_tests([report], max_seconds=5.0, allowlist={"tests.cli.test_a::test_slow"})
        == []
    )
    allowlist_file = tmp_path / "allowlist.txt"
    allowlist_file.write_text("# comment\ntests.cli.test_a::test_slow\n", encoding="utf-8")
    assert guard.main([str(report), "--max-seconds", "5.0"]) == 1
    assert (
        guard.main([str(report), "--max-seconds", "5.0", "--allowlist", str(allowlist_file)]) == 0
    )
    assert guard.main([str(report), "--max-seconds", "10.0"]) == 0


def test_check_slow_tests_warn_mode_emits_annotations_and_ignores_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    guard = _load("check_slow_tests")
    missing = tmp_path / "missing.xml"
    assert guard.main(["--warn", "--max-seconds", "5.0", str(missing)]) == 0
    assert capsys.readouterr().out == ""

    report = tmp_path / "unit.xml"
    report.write_text(
        '<testsuite name="pytest">'
        '<testcase classname="tests.cli.test_a" name="test_ok" time="0.5"/>'
        '<testcase classname="tests.cli.test_a" name="test_slow" time="6.25"/>'
        "</testsuite>",
        encoding="utf-8",
    )
    assert guard.main(["--warn", "--max-seconds", "5.0", str(report)]) == 0
    out = capsys.readouterr().out
    assert "::warning::" in out
    assert "tests.cli.test_a::test_slow" in out
    assert "6.25s" in out
