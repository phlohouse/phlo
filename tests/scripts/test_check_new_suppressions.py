"""Verify suppression checker requires inline reasons for Python and TypeScript suppressions."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import check_new_suppressions


def test_typescript_suppressions_require_reason(tmp_path: Path) -> None:
    ts_file = tmp_path / "src" / "example.ts"
    ts_file.parent.mkdir(parents=True)
    ts_file.write_text(
        "// @ts-ignore\n"
        "const a = 1\n"
        "// @ts-expect-error // reason: upstream typing bug\n"
        "const b = 2\n"
        "// @ts-nocheck\n",
        encoding="utf-8",
    )
    diff = (
        "+++ b/src/example.ts\n"
        "@@ -0,0 +1,5 @@\n"
        "+// @ts-ignore\n"
        "+const a = 1\n"
        "+// @ts-expect-error // reason: upstream typing bug\n"
        "+const b = 2\n"
        "+// @ts-nocheck\n"
    )
    violations = check_new_suppressions.added_suppressions(diff, tmp_path)
    assert len(violations) == 2
    assert any("@ts-ignore" in v for v in violations)
    assert any("@ts-nocheck" in v for v in violations)
    assert not any("@ts-expect-error" in v for v in violations)


def test_a_file_that_was_never_added_is_checked_too(tmp_path, monkeypatch, capsys) -> None:
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
    (tmp_path / "new file.py").write_text("import os  # " + "noqa: F401\n")
    monkeypatch.setattr(sys, "argv", ["check", "--base", "HEAD"])
    assert check_new_suppressions.main() == 1
    assert "new file.py:1" in capsys.readouterr().out


def test_a_new_real_sleep_in_a_test_requires_a_reason(tmp_path: Path) -> None:
    lines = [
        "import asyncio, time",
        "time.sleep(0.1)",
        "await asyncio.sleep(delay)",
        "time.sleep(1)  # reason: the child process has no event to wait for",
        "await asyncio.sleep(0, result=1)",
        "client = Client(sleep=lambda _seconds: None)",
        "script = 'import time; time.sleep(60)'",
        "import time as clock; clock.sleep(5)",
        "from asyncio import sleep as pause; await pause(5)",
    ]
    source = "async def test_case():\n" + "".join(f"    {line}\n" for line in lines)
    names = ("test_example.py", "tests/support.py", "example.py")
    (tmp_path / "tests").mkdir()
    for name in names:
        (tmp_path / name).write_text(source, encoding="utf-8")
    added = "".join(f"+{line}\n" for line in source.splitlines())

    def violations(name: str) -> list[str]:
        diff = f"+++ b/{name}\n@@ -0,0 +1,10 @@\n{added}"
        return check_new_suppressions.added_suppressions(diff, tmp_path)

    for name in names[:2]:
        assert violations(name) == [
            f"{name}:3: time.sleep(0.1)",
            f"{name}:4: await asyncio.sleep(delay)",
            f"{name}:9: import time as clock; clock.sleep(5)",
            f"{name}:10: from asyncio import sleep as pause; await pause(5)",
        ]
    assert violations("example.py") == []


def test_an_ast_grep_exception_requires_a_reason(tmp_path: Path) -> None:
    lines = [
        "# ast-grep-ignore: no-tool-name-check",
        'a = engine == "trino"',
        "# ast-grep-ignore: no-tool-name-check, reason: an SQL dialect",
        'b = dialect == "trino"',
    ]
    (tmp_path / "engine.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    diff = "+++ b/engine.py\n@@ -0,0 +1,4 @@\n" + "".join(f"+{line}\n" for line in lines)
    assert check_new_suppressions.added_suppressions(diff, tmp_path) == [f"engine.py:1: {lines[0]}"]
