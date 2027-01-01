"""Check that commits carrying a coding tool's identity or attribution are rejected."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "check_commit_identity",
    Path(__file__).resolve().parents[2] / "scripts/check_commit_identity.py",
)
assert spec and spec.loader
identity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(identity)

PERSON = "Ada <ada@example.com>"
TOOL = "Claude <noreply@anthropic.com>"


def test_person_commit_with_plain_message_passes() -> None:
    message = "chore: remove .claude settings\n\nCo-authored-by: Bob <bob@example.com>\n"
    assert identity.problems("a" * 40, PERSON, PERSON, message) == []


def test_tool_author_committer_and_trailers_are_reported() -> None:
    message = (
        "feat: thing\n\n"
        "Generated with [Claude Code](https://claude.com/claude-code)\n"
        "Co-authored-by: Claude <noreply@anthropic.com>\n"
        "Claude-Session: https://claude.ai/code/session_1\n"
    )
    found = identity.problems("b" * 40, TOOL, TOOL, message)
    assert [line.split(": ", 1)[1].split()[0] for line in found[:2]] == ["author", "committer"]
    assert len(found) == 5


@pytest.mark.parametrize(
    "tool",
    [
        "Cursor Agent <cursoragent@cursor.com>",
        "Cursor <cursoragent@cursor.com>",
        "Copilot <198982749+Copilot@users.noreply.github.com>",
        "Codex <codex@openai.com>",
    ],
)
def test_other_tools_are_reported(tool: str) -> None:
    message = f"fix: thing\n\nCo-authored-by: {tool}\n"
    assert len(identity.problems("c" * 40, tool, tool, message)) == 3


@pytest.mark.parametrize(
    "line",
    [
        "Made with Cursor",
        "Made with [Cursor](https://cursor.com)",
        "Generated with GitHub Copilot",
        "Made by OpenAI Codex.",
        "Co-authored-by: Cursor",
    ],
)
def test_credit_lines_are_reported(line: str) -> None:
    assert len(identity.problems("c" * 40, PERSON, PERSON, f"fix: x\n\n{line}\n")) == 1


def test_a_database_cursor_is_no_tool() -> None:
    message = "fix: close the cursor\n\nThe rows were made by cursors that nobody closed.\nPages are created with cursor values.\n"
    assert identity.problems("d" * 40, PERSON, PERSON, message) == []


def test_range_check_reads_each_commit(tmp_path, monkeypatch) -> None:
    def git(*args: str, name: str = "Ada", email: str = "ada@example.com") -> str:
        env = {
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email,
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin:/usr/local/bin",
        }
        return subprocess.run(
            ["git", *args], cwd=tmp_path, env=env, check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", "feat: clean")
    git(
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "Merge main",
        name="Claude",
        email="noreply@anthropic.com",
    )
    monkeypatch.chdir(tmp_path)
    rows = identity.commits(base, git("rev-parse", "HEAD"))
    assert [row[3] for row in rows] == ["Merge main", "feat: clean"]
    found = [problem for row in rows for problem in identity.problems(*row)]
    assert len(found) == 2
